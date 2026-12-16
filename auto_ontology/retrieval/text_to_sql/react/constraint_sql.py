# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Proofs for published PostgreSQL measure constraints, independent of retrieval.

Walk SELECT scopes from the inside out. Expressions propagate *dependencies*
(including through renamed columns), but only unmodified columns prove join
keys, grouping and filter predicates. Keep each occurrence of a physical
table separate, even if another subquery reads the same table. Unknown shapes
with protected dependencies are refused. Never echo SQL or predicate values.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date

from sqlglot import exp
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.scope import Scope, traverse_scope

from auto_ontology.semantic.constraints.models import SqlConstraint

_Column = tuple[int, str]  # physical table expression identity, column name
_UNAVAILABLE = "This calculation is unavailable under the current semantic policy."
_UNPROVEN = (
    "Cannot verify protected measure lineage. Use explicit columns, simple SELECT "
    "projections and independently grouped details joined directly to the parent."
)


@dataclass
class _Field:
    origins: set[_Column]
    direct: _Column | None = None


@dataclass
class _Relation:
    tables: dict[int, exp.Table]
    fields: dict[str, _Field] | None = None  # None on physical tables
    stars: list[_Relation] = field(default_factory=list)
    grouped: frozenset[_Column] | None = None
    uncertain: bool = False
    lateral: _Select | None = None

    def lookup(self, name: str) -> _Field:
        if self.fields is None:
            col = next(iter(self.tables)), name
            return _Field({col}, col)
        explicit = self.fields.get(name)
        return _combine([explicit] if explicit else [], self.stars, name)

    def exposes(self, col: _Column) -> bool:
        if col[0] not in self.tables:
            return False
        return (
            self.fields is None
            or any(col in f.origins for f in self.fields.values())
            or any(s.exposes(col) for s in self.stars)
        )


def _combine(fields: list[_Field], sources: list[_Relation], name: str) -> _Field:
    for src in sources:
        f = src.lookup(name)
        if f.origins:
            fields.append(f)
    if len(fields) == 1:
        return fields[0]
    return _Field({col for f in fields for col in f.origins})


def _conjuncts(condition: exp.Expression | None) -> list[exp.Expression]:
    if condition is None:
        return []
    condition = condition.unnest()
    if isinstance(condition, exp.And):
        return list(condition.flatten())
    return [condition]


class _Select:
    """The sources and output of a single SELECT in the statement."""

    def __init__(self, scope: Scope, outputs: dict[Scope, _Relation]):
        self.scope = scope
        self.sql = scope.expression
        self.sources: dict[str, _Relation] = {}
        for alias, (_, src) in scope.selected_sources.items():
            if isinstance(src, exp.Table):
                relation = _Relation({id(src): src})
            else:
                relation = outputs[src]
            self.sources[alias] = relation
        self.tables = {
            k: v for src in self.sources.values() for k, v in src.tables.items()
        }
        self.joins = self.sql.args.get("joins") or []
        source = self.sql.args.get("from_")
        self.first = self.sources.get(source.this.alias_or_name) if source else None
        self.where = self.sql.args.get("where")
        self.aggregates = list(scope.find_all(exp.AggFunc))
        group = self.sql.args.get("group")
        self.complex_group = group is not None and any(
            value for k, value in group.args.items() if k != "expressions"
        )
        self.grouped = self._group()
        # Positional renaming of a table or SELECT * requires a physical
        # column order unavailable in a constraint. Never guess the mapping.
        self.renamed = any(
            ref.alias_column_names for ref, _ in self.scope.selected_sources.values()
        ) or bool(scope.outer_columns and any(s.is_star for s in self.sql.selects))
        self.uncertain = (
            self.renamed
            or self.first is None
            or len(self.sources) != len(self.joins) + 1
            # Reusing a CTE can make two aliases share a physical identity.
            # A key of the first alias must not satisfy the second join.
            or len(self.tables) != sum(len(src.tables) for src in self.sources.values())
            or bool(self.sql.args.get("laterals"))
            # These can emit multiple rows even with an exact GROUP BY.
            or any(scope.find_all(exp.Anonymous, exp.Explode, exp.GenerateSeries))
            or any(table.args.get("sample") for table in self.tables.values())
            or bool(scope.subquery_scopes)
            or (
                not scope.is_root
                and any(self.sql.args.get(k) for k in ("limit", "offset"))
            )
            or any(
                (not col.table and col.name in self.sources)
                or (col.is_star and col.parent is not self.sql)
                for col in scope.find_all(exp.Column)
            )
            or self.complex_group
            or self.first.lateral is not None
            or (
                scope.is_subquery
                and not isinstance(scope.parent.expression, exp.Lateral)
            )
        )
        self.output = self._project()

    def owners(self, col: exp.Column | exp.Star) -> list[_Relation]:
        if isinstance(col, exp.Column) and col.table:
            src = self.sources.get(col.table)
            return [src] if src else []
        return list(self.sources.values())

    def resolve(self, col: exp.Column) -> _Field:
        return _combine([], self.owners(col), col.name)

    def direct(self, expr: exp.Expression) -> _Column | None:
        expr = expr.unnest()
        return self.resolve(expr).direct if isinstance(expr, exp.Column) else None

    def reads(self, expr: exp.Expression) -> set[_Column]:
        refs = set()
        for col in expr.find_all(exp.Column):
            if col.find_ancestor(exp.Select) is not self.sql:
                continue
            refs.update(self.resolve(col).origins)
            if not col.table and (src := self.sources.get(col.name)):
                refs.update((table, "*") for table in src.tables)
        return refs

    def uses(self, measure: _Column) -> bool:
        if self.renamed:
            return True
        for subquery in (*self.scope.subquery_scopes, *self.scope.udtf_scopes):
            # SQLGlot excludes qualified stars from external_columns. A
            # correlated whole row still exposes every protected field.
            if any(
                col.is_star
                and col.table in self.sources
                and self.sources[col.table].exposes(measure)
                for col in subquery.expression.find_all(exp.Column)
            ):
                return True
            if any(
                measure in self.resolve(col).origins
                or (
                    not col.table
                    and col.name in self.sources
                    and self.sources[col.name].exposes(measure)
                )
                for col in subquery.external_columns
            ):
                return True
        for col in self.scope.find_all(exp.Column):
            if measure in self.resolve(col).origins:
                return True
            if (
                not col.table
                and (src := self.sources.get(col.name))
                and src.exposes(measure)
            ):
                return True  # PostgreSQL whole-row reference, e.g. row_to_json(p)
        for star in self.scope.find_all(exp.Star):
            if isinstance(star.parent, exp.Count):
                continue
            target = star.parent if isinstance(star.parent, exp.Column) else star
            if (
                self.scope.is_root
                or self.scope.is_subquery
                or not isinstance(target.parent, exp.Select)
            ):
                if any(src.exposes(measure) for src in self.owners(target)):
                    return True
        return False

    def _group(self) -> frozenset[_Column] | None:
        group = self.sql.args.get("group")
        if not group or self.complex_group:
            return None
        result = set()
        for term in group.expressions:
            if isinstance(term, exp.Literal) and term.is_int:
                idx = int(term.this)
                if not 1 <= idx <= len(self.sql.selects):
                    return None
                term = self.sql.selects[idx - 1].unalias()
            ref = self.direct(term)
            if not ref:
                return None
            result.add(ref)
        return frozenset(result)

    def _project(self) -> _Relation:
        fields: dict[str, _Field] = {}
        result = _Relation(self.tables, fields)
        result.uncertain = self.uncertain or any(
            src.uncertain for src in self.sources.values()
        )
        for i, item in enumerate(self.sql.selects):
            if item.is_star:
                result.stars.extend(self.owners(item))
                continue
            name = (
                self.scope.outer_columns[i]
                if i < len(self.scope.outer_columns)
                else item.output_name
            )
            # Even a constant or COUNT(*) can filter away an unmatched
            # parent if the outer WHERE refers to that detail projection.
            origins = self.reads(item) or {(table, "*") for table in self.tables}
            if not name and isinstance(item, exp.AggFunc):
                name = item.key
            if name in fields:
                origins.update(fields[name].origins)
                fields[name] = _Field(origins)
            else:
                fields[name] = _Field(origins, self.direct(item.unalias()))
        # A second join could multiply a detail even after successful grouping.
        if self.joins:
            result.uncertain = True
        elif self.sql.args.get("group"):
            result.grouped = self.grouped
        elif self.sources and not self.aggregates:
            result.grouped = next(iter(self.sources.values())).grouped
        return result


def _lineage(statement: exp.Expression) -> list[_Select]:
    outputs: dict[Scope, _Relation] = {}
    steps = {}
    scopes = traverse_scope(statement)
    # A CTE is only part of the calculation when a reachable SELECT uses it.
    used = {scopes[-1]}
    for scope in reversed(scopes):
        if scope in used:
            used.update(scope.subquery_scopes)
            used.update(
                src
                for _, src in scope.selected_sources.values()
                if isinstance(src, Scope)
            )
    for scope in scopes:
        if scope not in used:
            continue
        if isinstance(scope.expression, exp.Lateral):
            # SQLGlot introduces a UDTF scope around the correlated SELECT.
            (inner,) = scope.subquery_scopes
            outputs[scope] = replace(outputs[inner], lateral=steps[inner])
            continue
        if not isinstance(scope.expression, exp.Select):
            raise ValueError("unsupported scope")
        step = _Select(scope, outputs)
        outputs[scope] = step.output
        steps[scope] = step
    if not steps:
        raise ValueError("missing SELECT")
    return list(steps.values())


_REVERSE = {"lt": "gt", "gt": "lt", "lte": "gte", "gte": "lte", "eq": "eq"}
_Comparison = tuple[_Column, _Column, str]


def _predicates(steps: list[_Select], parent: int) -> dict[str, list[tuple[str, str]]]:
    """Only mandatory literal predicates prior to, or at, the first combine."""
    facts = defaultdict(list)
    for step in steps:
        for term in _conjuncts(step.where.this if step.where else None):
            if not isinstance(
                term, (exp.EQ, exp.LT, exp.LTE, exp.GT, exp.GTE, exp.Between)
            ):
                continue
            left = step.direct(term.this)
            if isinstance(term, exp.Between):
                if term.args.get("symmetric"):
                    continue
                pairs = [("gte", term.args["low"]), ("lte", term.args["high"])]
            elif left:
                pairs = [(term.key, term.expression)]
            else:
                left = step.direct(term.expression)
                pairs = [(_REVERSE[term.key], term.this)]
            if left and left[0] == parent:
                for op, value in pairs:
                    if isinstance(value, exp.Cast) and value.is_type("date"):
                        value = value.this
                    if isinstance(value, exp.Literal):
                        facts[left[1]].append((op, value.this))
        if step.joins or step.aggregates or step.sql.args.get("group"):
            break
    return facts


def _matches(
    rule: SqlConstraint, facts: dict, steps: list[_Select], parent: int
) -> bool:
    if rule.issuer_column:
        issuers = {v for op, v in facts[rule.issuer_column] if op == "eq"}
        if issuers != {rule.issuer_value}:
            return False
    if rule.unit_column:
        col = rule.unit_column
        units = {v for op, v in facts[col] if op == "eq"}
        if units:
            if units != {rule.unit}:
                return False
        else:
            # A per-unit result must identify the unit in its final output.
            # GROUP BY alone can leave indistinguishable rows in the answer.
            groups = [step for step in steps if step.aggregates]
            if not groups or any(
                (parent, col) not in (step.grouped or ()) for step in groups
            ):
                return False
            if not any(
                steps[-1].direct(item.unalias()) == (parent, col)
                for item in steps[-1].sql.selects
            ):
                return False
    if not rule.date_column:
        return True
    lower, upper = rule.valid_from is None, rule.valid_until is None
    for op, value in facts[rule.date_column]:
        try:
            day = date.fromisoformat(value)
        except ValueError:
            continue
        if rule.valid_from and op in ("eq", "gt", "gte"):
            lower |= day >= rule.valid_from
        if rule.valid_until and op in ("eq", "lt", "lte"):
            upper |= day < rule.valid_until or (op == "lt" and day == rule.valid_until)
    return lower and upper


def _comparisons(
    terms: list[exp.Expression],
    parent: int,
    step: _Select,
    detail: _Select,
) -> set[_Comparison] | None:
    """Only simple comparisons of direct columns are provable join predicates."""
    result = set()
    for term in terms:
        # Discovery treats versions with an absent end as open-ended. The
        # only allowed disjunction is a null check on that exact endpoint.
        null_check = None
        if isinstance(term, exp.Or):
            term, null_check = term.this.unnest(), term.expression.unnest()
            if isinstance(term, exp.Is):
                term, null_check = null_check, term
            if (
                not isinstance(null_check, exp.Is)
                or null_check.args.get("negate")
                or not isinstance(null_check.expression, exp.Null)
            ):
                return None
        if not isinstance(term, (exp.EQ, exp.LT, exp.LTE, exp.GT, exp.GTE)):
            return None
        p, d = step.direct(term.this), detail.direct(term.expression)
        op = term.key
        if not p or p[0] != parent:
            p, d = step.direct(term.expression), detail.direct(term.this)
            op = _REVERSE[op]
        if not p or not d:
            return None
        if null_check is not None:
            if op != "gt" or step.direct(null_check.this) != p:
                return None
            op = "gt_or_null"
        result.add((p, d, op))
    return result


def _join_error(
    step: _Select, join: exp.Join, parent: int, child: int, rule: SqlConstraint
) -> str | None:
    if rule.join_policy == "prohibit":
        return (
            f"The reviewed rule prohibits joining {rule.child_table} for this measure."
        )
    if rule.population == "all_parents":
        if join.side != "LEFT":
            return (
                f"Use LEFT JOIN from {rule.parent_table} to retain unmatched parents."
            )
    elif join.side or join.kind not in ("", "INNER"):
        return f"Use an INNER JOIN from {rule.parent_table} for the matched population."
    detail = step.sources[join.alias_or_name]
    keys = {(child, key) for key in rule.child_keys}
    if rule.join_policy == "preaggregate" and detail.grouped != keys:
        return f"Pre-aggregate {rule.child_table} independently with GROUP BY {', '.join(rule.child_keys)} before joining."
    if rule.join_policy == "allow" and rule.cardinality != "one_to_one":
        return _UNPROVEN

    pairs = {
        ((parent, p), (child, c), "eq")
        for p, c in zip(rule.parent_keys, rule.child_keys, strict=True)
    }
    time = set()
    if rule.event_column:
        event = child, rule.event_column
        time = {
            ((parent, rule.start_column), event, "lte"),
            ((parent, rule.end_column), event, "gt_or_null"),
        }
    actual = _comparisons(_conjuncts(join.args.get("on")), parent, step, step)
    if actual is None:
        return (
            "Use only the reviewed key pairs and effective interval as join predicates."
        )
    if join.args.get("using") and len(step.sources) == 2:
        for key in join.args["using"]:
            p = step.first.lookup(key.name).direct
            d = detail.lookup(key.name).direct
            actual.add((p, d, "eq"))
    if inner := detail.lateral:
        # The single supported correlation restricts the event interval
        # *before* grouping by the key. Grouping by event time instead would
        # allow multiple matching rows for the same parent version.
        if (
            not time
            or inner.first.fields is not None
            or not inner.where
            or len(inner.scope.external_columns) != 3
            or any(not col.table for col in inner.scope.find_all(exp.Column))
        ):
            return _UNPROVEN
        interval = _comparisons(_conjuncts(inner.where.this), parent, step, inner)
        if interval != time:
            return f"Filter {rule.event_column} against the parent start (inclusive) and end (exclusive or NULL) inside the LATERAL subquery."
        actual.update(interval)
    if not pairs <= actual:
        keys = " AND ".join(
            f"{rule.parent_table}.{p} = {rule.child_table}.{c}"
            for p, c in zip(rule.parent_keys, rule.child_keys)
        )
        return f"Join on every reviewed key pair: {keys}."
    if not time <= actual:
        return f"Require {rule.event_column} >= {rule.start_column} AND ({rule.event_column} < {rule.end_column} OR {rule.end_column} IS NULL) before combining rows."
    if actual != pairs | time:
        return "Remove extra join conditions. Join on the reviewed key pairs and effective interval only."
    return None


def _disjoint(rule: SqlConstraint, facts: dict) -> bool:
    """A sibling version can be ignored only when excluded by the query."""
    for column, value in (
        (rule.issuer_column, rule.issuer_value),
        (rule.unit_column, rule.unit),
    ):
        if column and any(op == "eq" and v != value for op, v in facts[column]):
            return True
    if rule.date_column:
        for op, value in facts[rule.date_column]:
            try:
                day = date.fromisoformat(value)
            except ValueError:
                continue
            if (
                rule.valid_from
                and op in ("eq", "lt", "lte")
                and (day < rule.valid_from or (day == rule.valid_from and op == "lt"))
            ):
                return True
            if (
                rule.valid_until
                and op in ("eq", "gt", "gte")
                and day >= rule.valid_until
            ):
                return True
    return False


def _table_is(
    table: exp.Table, schema: str, name: str, default_schema: str | None
) -> bool:
    db = table.db or default_schema
    return table.name == name and (not db or db == schema)


def _plain_measure(item: exp.Expression) -> bool:
    """A projection may format the value, but may not invent a conversion."""
    expr = item.unalias().unnest()
    aggregated = False
    while not isinstance(expr, exp.Column):
        if isinstance(expr, exp.AggFunc) and not aggregated:
            aggregated = True
        elif (
            isinstance(expr, exp.Cast)
            and expr.to.this == exp.DataType.Type.DECIMAL
            and (not expr.to.expressions or isinstance(expr.this.unnest(), exp.AggFunc))
        ):
            pass
        elif isinstance(expr, exp.Round):
            target = expr.this.unnest()
            if isinstance(target, exp.Cast):
                target = target.this.unnest()
            decimals = expr.args.get("decimals")
            if (
                not isinstance(target, exp.AggFunc)
                or decimals
                and not isinstance(decimals, exp.Literal)
            ):
                return False
        elif isinstance(expr, exp.Coalesce) and expr.expressions == [
            exp.Literal.number(0)
        ]:
            pass
        else:
            return False
        expr = expr.this.unnest()
    return True


def _validate_measure(
    steps: list[_Select],
    measure: _Column,
    active: list[SqlConstraint],
    facts: dict,
    default_schema: str | None,
) -> str | None:
    parent, _ = measure
    if any(r.blocked for r in active):
        return _UNAVAILABLE
    if not all(_matches(r, facts, steps, parent) for r in active):
        return (
            "Qualify the protected measure with its reviewed issuer, unit and "
            "effective date predicates in WHERE before aggregation. Use an "
            "inclusive start and exclusive end, or clarify the intended scope."
        )
    if len({(r.unit, r.population) for r in active}) > 1:
        return "Clarify which reviewed population and unit to use for this calculation."
    allowed = set.intersection(*(set(r.aggregations) for r in active))
    if not allowed:
        return _UNAVAILABLE
    matched = set()
    aggregated = False
    for step in steps:
        if step.uncertain:
            return _UNPROVEN
        if step.joins and parent not in step.first.tables:
            return f"Start from {active[0].parent_table} and join each detail to it."
        for join in step.joins:
            detail = step.sources.get(join.alias_or_name)
            if not detail or detail.uncertain or len(detail.tables) != 1:
                return _UNPROVEN
            child, table = next(iter(detail.tables.items()))
            applicable = [
                r
                for r in active
                if _table_is(table, r.child_schema, r.child_table, default_schema)
            ]
            if not applicable:
                return (
                    "Remove joins outside the reviewed relationships for this measure."
                )
            for rule in applicable:
                problem = _join_error(step, join, parent, child, rule)
                if problem:
                    return problem
                matched.add(rule.id)
        if active[0].population == "all_parents":
            filters = [
                step.where,
                step.sql.args.get("having"),
                *step.scope.find_all(exp.Filter),
            ]
            if any(
                ref[0] != parent
                for clause in filters
                if clause is not None
                for ref in step.reads(clause)
            ):
                return "Filter detail rows in their own subquery before the LEFT JOIN to retain unmatched parents."
        aggregates_measure = False
        for agg in step.aggregates:
            refs = step.reads(agg)
            if measure not in refs:
                continue
            if aggregated:
                return "Aggregate the protected measure once at the requested grain. Do not re-aggregate an earlier total."
            aggregates_measure = True
            if agg.key not in allowed or isinstance(agg.this, exp.Distinct):
                return f"Use {', '.join(sorted(allowed))} on {active[0].measure} without DISTINCT. Equal values can belong to different rows."
            if (
                any(col[0] != parent for col in refs)
                or agg.find_ancestor(exp.Window)
                or not _plain_measure(agg)
            ):
                return "Aggregate the protected measure independently at the reviewed parent grain."
        for item in step.sql.selects:
            if measure not in step.reads(item):
                continue
            if not _plain_measure(item):
                return "Use the protected measure directly with a reviewed aggregation. Ratios, arithmetic and unit conversions require separate approval."
            if not step.scope.is_root and not (
                item.output_name
                or isinstance(item, exp.AggFunc)
                or step.scope.outer_columns
            ):
                return "Give each protected expression an explicit column alias."
        if step.sql.args.get("distinct"):
            return (
                "Remove DISTINCT. Equal measure values can belong to different parents."
            )
        if step.sql.args.get("group") and not aggregates_measure:
            keys = {(parent, k) for k in active[0].parent_keys}
            if not keys.issubset(step.grouped or ()):
                return "Keep each parent key. Grouping by measure values can collapse different rows."
        aggregated |= aggregates_measure
    if any(rule.population == "matched" and rule.id not in matched for rule in active):
        return "Use an INNER JOIN on the reviewed keys for the matched population."
    return None


def analyze_constraints(
    statement: exp.Expression,
    rules: list[SqlConstraint],
    *,
    default_schema: str | None = None,
) -> tuple[list[SqlConstraint], list[str]]:
    """Resolve protected dependencies and corrections against the actual SQL."""
    if not rules:
        return [], []
    # PostgreSQL folds unquoted identifiers only. A quoted alias may differ
    # from another relation only in case, and must not shadow it in the map.
    statement = normalize_identifiers(statement.copy(), dialect="postgres")
    tables = list(statement.find_all(exp.Table))
    candidates = [
        r
        for r in rules
        if any(
            _table_is(t, r.parent_schema, r.parent_table, default_schema)
            for t in tables
        )
    ]
    if not candidates:
        return [], []
    # Preserve unrelated reads even in a shape we cannot prove, e.g. a
    # UNION of detail counts. A positional alias or wildcard may hide a read.
    names = {r.measure for r in candidates} | {t.alias_or_name for t in tables}
    if not (
        any(c.name in names for c in statement.find_all(exp.Column))
        or any(
            not isinstance(star.parent, exp.Count)
            for star in statement.find_all(exp.Star)
        )
        or any(
            alias.args.get("columns") for alias in statement.find_all(exp.TableAlias)
        )
    ):
        return [], []
    try:
        steps = _lineage(statement)
        errors = []
        applicable = {}
        physical = {ref: table for step in steps for ref, table in step.tables.items()}
        for parent, table in physical.items():
            by_measure = defaultdict(list)
            for rule in candidates:
                if _table_is(
                    table, rule.parent_schema, rule.parent_table, default_schema
                ):
                    by_measure[rule.measure].append(rule)
            for name, versions in by_measure.items():
                measure = parent, name
                chain = [step for step in steps if parent in step.tables]
                if not any(step.uses(measure) for step in chain):
                    continue
                if any(
                    not any(a.output is src for src in b.sources.values())
                    for a, b in zip(chain, chain[1:])
                ):
                    return candidates, [_UNPROVEN]
                facts = _predicates(chain, parent)
                active = [r for r in versions if not _disjoint(r, facts)] or versions
                for rule in active:
                    applicable[rule.id, rule.version] = rule
                error = _validate_measure(chain, measure, active, facts, default_schema)
                if error:
                    errors.append(error)
        if _UNAVAILABLE in errors:
            return list(applicable.values()), [_UNAVAILABLE]
        return list(applicable.values()), list(dict.fromkeys(errors))
    except Exception:  # An unsupported shape is never a policy waiver.
        return candidates, [_UNPROVEN]


def applicable_constraints(
    statement: exp.Expression,
    rules: list[SqlConstraint],
    *,
    default_schema: str | None = None,
) -> list[SqlConstraint]:
    """Protected dependencies, including unavailable rules and invalid queries."""
    return analyze_constraints(statement, rules, default_schema=default_schema)[0]


def validate_constraints(
    statement: exp.Expression,
    rules: list[SqlConstraint],
    *,
    default_schema: str | None = None,
) -> list[str]:
    """Return corrections for this statement, or [] when its protected reads pass."""
    return analyze_constraints(statement, rules, default_schema=default_schema)[1]
