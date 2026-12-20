# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local view evidence with bounded parsing and sanitized expression summaries."""

from collections import defaultdict
from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from auto_ontology.semantic.cancellation import is_cancelled

from ._snapshot import Record

if TYPE_CHECKING:
    from .provider import Relation

_MAX_DEPTH = 16
_MAX_NODES = 2400
_MAX_BYTES = 32_768
_MAX_OUTPUTS = 128


class Unresolved(Exception):
    """An access, resolution, shape or complexity check failed."""


def _unique(refs: list[Record]) -> list[Record]:
    return list({(r["table_id"], r.get("column_id")): r for r in refs}.values())


def _empty() -> Record:
    return dict(
        status="unresolved",
        row="Row meaning could not be verified from accessible SQL.",
        grain="unknown",
        sources=[],
        joins=[],
        filters=[],
        grouping=[],
        ordering=[],
        warnings=["Unavailable, unsupported or restricted view definition"],
    )


def missing() -> Record:
    return dict(
        status="unresolved",
        operation="unknown",
        expression="",
        inputs=[],
        origins=[],
        warnings=["Lineage unavailable"],
    )


def _label(ref: Record) -> str:
    return ref["table"] + ("." + ref["column"] if "column" in ref else "")


@dataclass
class Result:
    facts: Record
    outputs: dict[str, Record]
    keys: tuple[tuple[str, ...], ...] = ()

    def field(self, name: str) -> Record:
        return self.outputs[name.lower()]


def _has_forbidden(query: exp.Expression) -> bool:
    # Unrecognized functions, virtual table calls and recursion require special
    # execution rules. Resolve neither values nor derivatives of their outputs.
    for n in query.walk():
        if isinstance(n, exp.Anonymous) and n.name.upper() in {
            "DATETIME",
            "STRFTIME",
            "JULIANDAY",
        }:
            continue
        if isinstance(n, (exp.Anonymous, exp.Placeholder, exp.Parameter, exp.Command)):
            return True
        if isinstance(n, exp.Table) and (
            not isinstance(n.this, exp.Identifier)
            or n.catalog
            or (n.db and n.db.lower() != "main")
        ):
            return True
        if isinstance(n, exp.With) and n.args.get("recursive"):
            return True
    return False


def _format(
    expr: exp.Expression, columns: dict[int, Record], nested: dict[int, Result]
) -> str:
    """Render operations from typed nodes only. Never echo SQL source slices."""

    def render(node: exp.Expression, depth: int = 0) -> str:
        if depth > 36:
            raise Unresolved

        def sub(e: exp.Expression) -> str:
            return render(e, depth + 1)

        if isinstance(node, exp.Column):
            return columns[id(node)]["expression"]
        if isinstance(node, exp.Literal):
            if not node.is_string and node.this in {"0", "1", "100"}:
                return node.this
            return "‹value›"
        if isinstance(node, exp.Null):
            return "NULL"
        if isinstance(node, exp.Boolean):
            return "true" if node.this else "false"
        if isinstance(node, exp.Star):
            return "*"
        if isinstance(node, exp.Paren):
            return "(" + sub(node.this) + ")"
        if isinstance(node, exp.Subquery):
            result = nested[id(node.this)]
            return "(" + next(iter(result.outputs.values()))["expression"] + ")"
        if isinstance(node, exp.Between):
            return f"{sub(node.this)} between {sub(node.args['low'])} and {sub(node.args['high'])}"
        if isinstance(node, exp.Cast):
            return f"CAST({sub(node.this)} AS {node.to.this.name})"
        if isinstance(node, exp.Window):
            over = [sub(k) for k in node.args.get("partition_by", ())]
            order = node.args.get("order")
            parts = []
            if over:
                parts.append("partition by " + ", ".join(over))
            if order:
                parts.append("order by " + ", ".join(sub(k) for k in order.expressions))
            if node.args.get("spec"):
                parts.append(sub(node.args["spec"]))
            return sub(node.this) + " over (" + " ".join(parts) + ")"
        if isinstance(node, exp.Ordered):
            return sub(node.this) + (
                " descending" if node.args.get("desc") else " ascending"
            )
        if isinstance(node, exp.Not):
            return "not (" + sub(node.this) + ")"
        if isinstance(node, exp.Neg):
            return "-" + sub(node.this)
        if isinstance(node, exp.Binary):
            op = {
                exp.EQ: "=",
                exp.NEQ: "≠",
                exp.GT: ">",
                exp.LT: "<",
                exp.GTE: "≥",
                exp.LTE: "≤",
                exp.Mul: "×",
                exp.Div: "/",
                exp.Sub: "−",
                exp.Add: "+",
                exp.And: "and",
                exp.Or: "or",
                exp.Is: "is",
                exp.Mod: "%",
                exp.DPipe: "||",
                exp.Like: "like",
            }.get(type(node))
            if op is None:
                raise Unresolved
            return sub(node.this) + " " + op + " " + sub(node.expression)
        if isinstance(node, (exp.Func, exp.Distinct, exp.WindowSpec)):
            name = node.sql_name() if isinstance(node, exp.Func) else node.key.upper()
            if isinstance(node, exp.Anonymous):
                name = node.name.upper()
            return name + "(" + ", ".join(sub(c) for c in node.iter_expressions()) + ")"
        raise Unresolved

    result = render(expr)
    if len(result) > 1000:
        raise Unresolved
    return result


def _operation(node: exp.Expression) -> str:
    if isinstance(node, exp.Column):
        return "projection"
    if isinstance(node, exp.Literal):
        return "constant"
    if node.find(exp.Window):
        return "window"
    aggregate = node.find(exp.AggFunc)
    if aggregate:
        return aggregate.sql_name().lower()
    return "calculation"


def _grain(sources: dict[str, Result], joins: list[exp.Join]) -> list[str]:
    """Which input rows can be joined without multiplying their population?"""
    edges: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for join in joins:
        on = join.args.get("on")
        if not on:
            continue
        for term in on.flatten() if isinstance(on, exp.And) else [on]:
            if not isinstance(term, exp.EQ):
                continue
            a, b = term.this, term.expression
            if isinstance(a, exp.Column) and isinstance(b, exp.Column):
                edges[a.table][b.table].add(b.name.lower())
                edges[b.table][a.table].add(a.name.lower())
    result = []
    for anchor in sources:
        seen = {anchor}
        todo = [anchor]
        while todo:
            a = todo.pop()
            for b, columns in edges[a].items():
                if b not in seen and any(set(k) <= columns for k in sources[b].keys):
                    seen.add(b)
                    todo.append(b)
        if len(seen) == len(sources):
            result.append(anchor)
    return result


def _scale(expr: exp.Expression, columns: dict[int, Record]) -> list[Record]:
    """Record use of a column in arithmetic without assigning business intent."""
    scales = []

    def tag(n: exp.Expression, scale: str) -> None:
        n = n.unnest()
        if isinstance(n, exp.Column):
            item = columns[id(n)]
            if item["operation"] == "projection" and len(item["inputs"]) == 1:
                scales.append({"input": item["inputs"][0], "unit": scale})

    for sub in expr.find_all(exp.Sub):
        left = sub.this.unnest()
        right = sub.expression.unnest()
        # Require a multiplication by the complement. Subtraction alone
        # (e.g. a balance minus a charge) need not describe any kind of rate.
        parent = sub.parent
        while isinstance(parent, exp.Paren):
            parent = parent.parent
        if not isinstance(parent, exp.Mul):
            if isinstance(left, (exp.Column, exp.Mul)):
                tag(right, "same unit as minuend")
            continue
        if isinstance(left, exp.Literal) and left.is_number and left.this == "1":
            if (
                isinstance(right, exp.Div)
                and isinstance(right.expression, exp.Literal)
                and right.expression.this == "100"
            ):
                tag(right.this, "percentage points")
            else:
                tag(right, "fraction")
    return scales


def _project(
    scope: Scope, relations: dict[str, Result], nested: dict[int, Result]
) -> Result:
    node = scope.expression
    if isinstance(node, exp.Union):
        # Read branches in SQL order directly from the syntax tree. The
        # optimizer's intermediate scope attributes vary across releases.
        left, right = (
            nested[id(part.unnest())] for part in (node.this, node.expression)
        )
        if len(left.outputs) != len(right.outputs):
            raise Unresolved
        unique = node.args.get("distinct") is not False
        facts = _empty()
        sources = _unique(left.facts["sources"] + right.facts["sources"])
        title = (
            "distinct combination"
            if unique
            else "combined record with duplicates retained"
        )
        facts.update(
            status="resolved",
            grain="union" if unique else "union all",
            row=f"One {title} from " + " or ".join(r["table"] for r in sources) + ".",
            sources=sources,
            warnings=[],
            branches=[left.facts, right.facts],
        )
        order = node.args.get("order")
        if order:
            for k in order.expressions:
                if (
                    not isinstance(k.this, exp.Column)
                    or k.this.name.lower() not in left.outputs
                ):
                    raise Unresolved
                facts["ordering"].append(
                    k.this.name
                    + (" descending" if k.args.get("desc") else " ascending")
                )
        outputs = {}
        for index, ((key, a), b) in enumerate(
            zip(left.outputs.items(), right.outputs.values(), strict=True)
        ):
            outputs[key] = dict(
                status="resolved",
                operation=facts["grain"],
                expression=a["expression"] + " or " + b["expression"],
                inputs=_unique(a["inputs"] + b["inputs"]),
                origins=_unique(a["origins"] + b["origins"]),
                warnings=[],
            )
            # Different fixed strings can tag the two source populations.
            # Keep only the source identities, never the literal labels.
            if (
                a["operation"] == b["operation"] == "constant"
                and len(left.facts["sources"]) == len(right.facts["sources"]) == 1
                and len(sources) == 2
            ):
                x, y = (
                    part.unnest().selects[index].unalias()
                    for part in (node.this, node.expression)
                )
                if x.is_string and y.is_string and x.this != y.this:
                    outputs[key]["distinct_branch_labels"] = [
                        r["table"] for r in sources
                    ]
        return Result(facts, outputs)
    if not isinstance(node, exp.Select):
        raise Unresolved
    sources = {}
    for alias, (_, src) in scope.selected_sources.items():
        sources[alias] = (
            relations[src.name.lower()]
            if isinstance(src, exp.Table)
            else nested[id(src.expression)]
        )
    if not sources:
        raise Unresolved
    columns = {}
    for c in scope.columns:
        columns[id(c)] = sources[c.table].field(c.name)

    def inputs(n: exp.Expression, key: str = "inputs") -> list[Record]:
        refs = []
        for c in n.find_all(exp.Column):
            if id(c) in columns:
                refs.extend(columns[id(c)][key])
        for q in n.find_all(exp.Subquery):
            for f in nested[id(q.this)].outputs.values():
                refs.extend(f[key])
        return _unique(refs)

    def render(n: exp.Expression) -> str:
        return _format(n, columns, nested)

    outputs = {}
    for item in node.selects:
        key = item.alias_or_name.lower()
        if key in outputs or not key:
            raise Unresolved
        value = item.unalias()
        # Partition and ordering keys affect a window, but they are not
        # operands of the aggregate being applied to its rows.
        operand = value.this if isinstance(value, exp.Window) else value
        refs = inputs(operand)
        lineage = dict(
            status="resolved",
            operation=_operation(value),
            expression=render(value),
            inputs=refs,
            origins=inputs(operand, "origins"),
            warnings=[],
        )
        # A column may name a calculation in a CTE or another view. A single
        # ultimate input alone does not establish unchanged meaning or scale.
        if isinstance(value, exp.Column) and columns[id(value)].get("direct"):
            lineage["direct"] = True
        if isinstance(value, exp.Window):
            lineage["partition"] = _unique(
                [ref for e in value.args.get("partition_by", []) for ref in inputs(e)]
            )
            lineage["ordering"] = (
                inputs(value.args["order"]) if value.args.get("order") else []
            )
        scales = _scale(value, columns)
        if scales:
            lineage["scales"] = scales
        if value.find(exp.Add):
            lineage["addition"] = True
        outputs[key] = lineage
    facts = _empty()
    facts.update(status="resolved", warnings=[])
    facts["sources"] = _unique(
        [
            ref
            for result in [
                *sources.values(),
                *(nested[id(s.expression)] for s in scope.subquery_scopes),
            ]
            for ref in result.facts["sources"]
        ]
    )
    facts["dependencies"] = {}
    for facet, clause in [
        ("filters", "where"),
        ("filters", "having"),
        ("grouping", "group"),
        ("ordering", "order"),
        ("filters", "limit"),
        ("filters", "offset"),
    ]:
        term = node.args.get(clause)
        if term:
            expressions = term.expressions or [term.args.get("expression") or term.this]
            for e in expressions:
                if (
                    isinstance(e, exp.Ordered)
                    and isinstance(e.this, exp.Column)
                    and id(e.this) not in columns
                ):
                    columns[id(e.this)] = outputs[e.this.name.lower()]
                facts[facet].append(
                    (clause + " " if clause in ("limit", "offset") else "") + render(e)
                )
                facts["dependencies"].setdefault(facet, []).extend(inputs(e))
    joins = node.args.get("joins", [])
    for join in joins:
        on = join.args.get("on")
        kind = " ".join(filter(None, (join.side, join.kind))) or (
            "inner" if on else "cross"
        )
        facts["joins"].append(
            kind.lower() + " join" + (" on " + render(on) if on else "")
        )
        if on:
            facts["dependencies"].setdefault("joins", []).extend(inputs(on))
    anchors = _grain(sources, joins)
    if joins and (not anchors or any(j.side for j in joins)):
        facts["warnings"].append("Joins can multiply rows or leave unmatched records.")
    names = [r["table"] for r in facts["sources"]]
    group = facts["grouping"]
    keys = []
    if group:
        grain = "group"
        row = "One group per " + ", ".join(group)
        key_fields = [k for k, d in outputs.items() if d["expression"] in group]
        if len(key_fields) == len(group):
            keys.append(tuple(key_fields))
    elif any(
        o["operation"] not in ("constant", "projection", "calculation", "window")
        for o in outputs.values()
    ):
        grain = "aggregate"
        row = "One aggregate over " + ", ".join(names)
    elif node.args.get("distinct"):
        grain = "distinct"
        row = "One distinct combination of " + ", ".join(
            q["expression"] for q in outputs.values()
        )
    elif joins and (not anchors or any(j.side for j in joins)):
        grain = "join"
        row = "One joined result from " + ", ".join(names)
    elif not joins and next(iter(sources.values())).facts.get("grain") not in (
        "source",
        "projection",
    ):
        first = next(iter(sources.values()))
        grain = "projection"
        row = first.facts["row"].removesuffix(".")
    else:
        grain = "join" if joins else "projection"
        anchor = anchors[0]
        primary = sources[anchor].facts["sources"][0]["table"]
        row = f"One record from {primary}"
        if joins:
            if sources[anchor].facts["grain"] == "source":
                # The reviewer cannot see catalog keys in the join strings.
                # Report the result of the key check, without implying that
                # every input row survives these joins or any later filter.
                facts["key_join_source"] = primary
            others = [n for n in names if n != primary]
            row += " joined with " + (
                ", ".join(others) if others else "the same source"
            )
        fields = {
            n.unalias().name.lower(): n.alias_or_name.lower()
            for n in node.selects
            if isinstance(n.unalias(), exp.Column) and n.unalias().table == anchor
        }
        keys.extend(
            tuple(fields[x] for x in k)
            for k in sources[anchor].keys
            if set(k) <= fields.keys()
        )
    if grain in ("group", "aggregate", "distinct"):
        # An unchanged SQL value need not have the same row context.
        # Do not carry source-row prose past a grain change, including
        # through a later view or CTE projecting the grouping key.
        for output in outputs.values():
            output.pop("direct", None)
            if output["operation"] == "projection" and output["expression"] in group:
                output["group_key"] = True
    if grain in ("group", "aggregate"):
        computed = [
            o["expression"]
            for o in outputs.values()
            if o["operation"] not in ("projection", "constant", "window", "calculation")
        ]
        if computed and len(computed[0]) < 180:
            row += " reporting " + computed[0]
    if any(k["operation"] == "window" for k in outputs.values()):
        row += " with window calculations"
        if grain == "projection":
            grain = "window"
    if facts["filters"]:
        row += " filtered by " + " and ".join(facts["filters"])
    facts.update(grain=grain, row=row + ".")
    # Sharing a CTE through several aliases should not duplicate its entire
    # dependency tree at every level when the evidence is serialized.
    inherited = [
        {
            k: v
            for k, v in r.facts.items()
            if k
            in ("row", "grain", "sources", "filters", "grouping", "joins", "ordering")
        }
        for r in [
            *sources.values(),
            *(nested[id(s.expression)] for s in scope.subquery_scopes),
        ]
        if r.facts["grain"] != "source"
    ]
    if inherited:
        facts["subqueries"] = inherited
    return Result(facts, outputs, tuple(keys))


def analyze(
    relations: dict[str, "Relation"],
    definitions: dict[str, str],
    dialect: str = "sqlite",
) -> dict[str, Result]:
    """Analyze a permitted dependency graph. Raw SQL is local to this call."""
    by_name = {t.name.lower(): t for t in relations.values()}
    schema = {t.name: {n: "TEXT" for n in t.columns} for t in relations.values()}
    resolved: dict[str, Result] = {}
    cached: dict[str, Result] = {}
    deadline = monotonic() + 4

    def source(t: "Relation", path: tuple[str, ...]) -> Result:
        if is_cancelled():
            raise InterruptedError("Documentation cancelled")
        if t.id in path or len(path) > _MAX_DEPTH or monotonic() > deadline:
            raise Unresolved
        if t.id in cached:
            return cached[t.id]
        view = None
        if t.kind == "view":
            sql = definitions[t.id]
            if len(sql.encode()) > _MAX_BYTES or len(t.columns) > _MAX_OUTPUTS:
                raise Unresolved
            statements = sqlglot.parse(sql, read=dialect)
            if (
                len(statements) != 1
                or not isinstance(statements[0], exp.Create)
                or statements[0].kind != "VIEW"
            ):
                raise Unresolved
            create = statements[0]
            target = (
                create.this.this if isinstance(create.this, exp.Schema) else create.this
            )
            if target.name.lower() != t.name.lower():
                raise Unresolved
            query = create.expression
            if _has_forbidden(query) or sum(1 for _ in query.walk()) > _MAX_NODES:
                raise Unresolved
            if len(by_name) != len(relations) or len(
                {n.lower() for n in t.columns}
            ) != len(t.columns):
                raise Unresolved
            # A nonempty schema already disables inference on SQLGlot 30.17.
            # Later versions removed infer_schema. Resolve every reference
            # against the scoped catalog again before recording any lineage.
            tree = qualify(
                query,
                dialect=dialect,
                schema=schema,
                quote_identifiers=False,
                identify=False,
            )
            scopes = traverse_scope(tree)
            if len(scopes) > 64 or sum(1 for _ in tree.walk()) > _MAX_NODES:
                raise Unresolved
            nested = {}
            for current in scopes:
                direct = {
                    s.name.lower(): source(by_name[s.name.lower()], (*path, t.id))
                    for _, s in current.selected_sources.values()
                    if isinstance(s, exp.Table)
                }
                nested[id(current.expression)] = _project(current, direct, nested)
            view = nested[id(tree)]
            names = tree.named_selects
            if isinstance(create.this, exp.Schema):
                names = [x.name for x in create.this.expressions]
            if [x.lower() for x in names] != [x.lower() for x in t.columns] or len(
                view.outputs
            ) != len(names):
                raise Unresolved
            rename = dict(zip(view.outputs, (n.lower() for n in names), strict=True))
            view.keys = tuple(tuple(rename[n] for n in key) for key in view.keys)
            view.outputs = dict(
                zip((x.lower() for x in names), view.outputs.values(), strict=True)
            )
            resolved[t.id] = view
        if len({n.lower() for n in t.columns}) != len(t.columns):
            raise Unresolved
        outputs = {}
        for name in t.columns:
            ref = t.reference(name)
            outputs[name.lower()] = dict(
                operation="projection",
                expression=_label(ref),
                inputs=[ref],
                origins=view.field(name)["origins"] if view else [ref],
                direct=not view or view.field(name).get("direct", False),
            )
        facts = dict(grain="source", sources=[t.reference()])
        keys = view.keys if view else tuple(tuple(x.lower() for x in k) for k in t.keys)
        result = Result(facts, outputs, keys)
        cached[t.id] = result
        return result

    for t in relations.values():
        if t.kind != "view":
            continue
        try:
            source(t, ())
        except InterruptedError:
            raise
        except Exception:
            # Parsing and resolution failures may include restricted SQL.
            resolved[t.id] = Result(_empty(), {n.lower(): missing() for n in t.columns})
    return resolved
