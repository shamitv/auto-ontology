# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Review eligible local relationships without creating or approving any link."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator

from auto_ontology.connectors.sqlite import SQLiteDatabase
from auto_ontology.semantic.cancellation import is_cancelled

from .provider import Provider, Scope
from . import addresses, inventory, measures
from .rules import add_checks
from ._snapshot import (
    Edge,
    Link,
    MAX_CATEGORIES,
    MIN_SUPPORT,
    Record,
    Table,
    Value,
    read,
)

_MAX_LINKS = 128
_MAX_PATHS = 12
_MAX_PATH_WORK = 1_000_000


def _edge(tables: dict[str, Table], label: str, link: Link) -> Edge | None:
    child, fk, parent, pk = link
    if child not in tables or parent not in tables:
        return None
    left, right = tables[child], tables[parent]
    left.keys.add(fk)
    right.keys.add(pk)
    if fk in left.composite_refs:
        return None
    source = left.columns.get(fk)
    target = right.columns.get(pk)
    if source is None or target is None:
        left.omit("missing complete key observations")
        return None
    # Exact typed values only. Never assume that coercion of a textual key
    # into a number or case folding would preserve a source's join semantics.
    kinds = {isinstance(v, str) for vs in (source, target) for v in vs if v is not None}
    if len(kinds) > 1:
        left.omit("mixed key types")
        return None
    if True in kinds and (left.has_collation or right.has_collation):
        left.omit("unsupported text key collation")
        return None
    counts = Counter(target)
    lookup = {v: i for i, v in enumerate(target) if v is not None and counts[v] == 1}
    matches = [lookup.get(v) for v in source]
    groups = Counter(i for i in matches if i is not None)
    population = dict(
        child_rows=len(source),
        parent_rows=len(target),
        null_child_keys=source.count(None),
        null_parent_keys=target.count(None),
        duplicate_parent_keys=sum(n > 1 for v, n in counts.items() if v is not None),
        orphan_rows=sum(v is not None and v not in counts for v in source),
        linked_unique_parents=len(groups),
        parents_without_children=len(target) - len(groups),
    )
    if not groups or any(
        population[k]
        for k in ("null_parent_keys", "duplicate_parent_keys", "orphan_rows")
    ):
        left.omit("key recheck failed")
        left.facts["T"].setdefault("failed_checks", []).append(
            dict(reference=fk, **population)
        )
        return None
    item = dict(
        child=child,
        reference=fk,
        parent=parent,
        target=pk,
        matched_child_rows=groups.total(),
        referenced_parents=len(groups),
        total_parents=len(target),
        max_children=max(groups.values()),
        **population,
    )
    left.facts[label] = right.facts[label] = item
    return Edge(label, link, matches, population)


def _paths(
    edges: list[Edge], start: str, seen: set[str], depth: int = 0
) -> Iterator[list[Edge]]:
    for edge in edges:
        child, _, parent, _ = edge.binding
        if child != start or parent in seen:
            continue
        yield [edge]
        if depth == 0:
            for path in _paths(edges, parent, seen | {parent}, 1):
                yield [edge, *path]


def _text(values: list[Value]) -> bool:
    return (
        all(v is None or isinstance(v, str) for v in values)
        and len(set(values) - {None}) > 1
    )


def _rank(counts: Counter) -> list[list]:
    return [list(x) for x in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


def _linked(
    target: Table,
    groups: dict[str, Counter[int]],
    group: str,
    path: list[Edge],
    public: bool,
) -> Record:
    per_group = Counter({k: len(v) for k, v in groups.items()})
    distinct = len({pos for matches in groups.values() for pos in matches})
    item = dict(
        group=group,
        path=[list(e.binding) for e in path],
        distinct_records=distinct,
        overlapping_groups=distinct < per_group.total(),
    )
    if not public:
        item["category_count"] = len(groups)
        return item
    item["distinct_records_by_category"] = _rank(per_group)
    # Sample independently per stratum. Frequencies break ties before
    # lexical ordering, so SQLite row and index order cannot choose examples.
    for name, values in target.columns.items():
        if name not in target.public or name in target.keys or not _text(values):
            continue
        examples = {}
        for category, matches in sorted(groups.items()):
            counter = Counter()
            for i, n in matches.items():
                if values[i] is not None:
                    counter[values[i]] += n
            examples[category] = [v for v, _ in _rank(counter)[:2]]
        item["linked_examples_for_" + name] = examples
        break
    return item


def _distributions(tables: dict[str, Table], edges: list[Edge]) -> None:
    budget = _MAX_PATH_WORK
    paths = Counter()
    for edge in edges:
        child, _, lookup, _ = edge.binding
        parent = tables[lookup]
        if edge.population["parent_rows"] > MAX_CATEGORIES or lookup == child:
            continue
        for j, (field, values) in enumerate(parent.columns.items()):
            if field in parent.keys or not _text(values):
                continue
            if is_cancelled():
                raise InterruptedError("Documentation cancelled")
            budget -= len(edge.parents)
            if budget < 0 or paths[child] >= _MAX_PATHS or paths[lookup] >= _MAX_PATHS:
                tables[child].omit("distribution budget")
                break
            groups = defaultdict(list)
            for row, position in enumerate(edge.parents):
                if position is not None and values[position] is not None:
                    groups[values[position]].append(row)
            if not groups:
                continue
            public = field in parent.public
            label = f"D{edge.label[1:]}.{j}"
            name = f"{lookup}.{field}"
            counts = Counter({k: len(rows) for k, rows in groups.items()})
            if not public and (
                len(values) < MIN_SUPPORT or min(counts.values()) < MIN_SUPPORT
            ):
                tables[child].omit("minimum category support")
                continue
            info = dict(
                group=name,
                via=edge.label,
                row_table=child,
                category_count=len(counts),
                classified_rows=counts.total(),
                # A distinct attribute of a multi-field parent can be
                # incidental. Only suggest a classification for a lookup
                # consisting of its key and this single descriptive field.
                simple_lookup=set(parent.packet["slots"].values())
                == {"", edge.binding[3], field},
            )
            if public:
                info["counts"] = _rank(counts)
            parent.facts[label] = tables[child].facts[label] = info
            paths[child] += 1
            paths[lookup] += 1
            # Start at the classified child rows and follow their other
            # outbound references. A record may occur under several categories.
            for joins in _paths(edges, child, {child, lookup}):
                end = joins[-1].binding[2]
                budget -= len(edge.parents) * len(joins)
                if budget < 0 or paths[end] >= _MAX_PATHS:
                    tables[end].omit("distribution budget")
                    continue
                reached = defaultdict(Counter)
                for cat, rows in groups.items():
                    for row in rows:
                        for step in joins:
                            row = step.parents[row]
                            if row is None:
                                break
                        if row is not None:
                            reached[cat][row] += 1
                if (
                    reached
                    and not public
                    and min(map(len, reached.values())) < MIN_SUPPORT
                ):
                    tables[end].omit("minimum category support")
                    continue
                if reached:
                    key = label + "." + ".".join(e.label for e in joins)
                    tables[end].facts[key] = _linked(
                        tables[end], reached, name, [edge, *joins], public
                    )
                    paths[end] += 1


def collect(
    connector: SQLiteDatabase,
    tables: dict[str, list[str]],
    links: list[Link],
    *,
    include_examples: bool = False,
) -> dict[str, Record]:
    """Use only permitted fields and active bindings supplied by the local DAL."""
    data = read(connector, tables, examples=include_examples)
    return _checks(data, tables, links)


def for_scope(
    source: Provider, scope: Scope, *, include_examples: bool
) -> dict[str, Record]:
    """Project an engine's observations through the same visibility and link checks."""
    data = source.snapshot(scope, examples=include_examples)
    if data.keys() != scope.relations.keys():
        raise ValueError("Source does not match this catalog")
    labels = {}
    fields = {}
    for ident, t in scope.relations.items():
        table = data[ident]
        if table.packet["slots"] != {
            "T": "",
            **{f"C{i}": name for i, name in enumerate(t.columns)},
        }:
            raise ValueError("Columns do not match this catalog")
        table.facts["T"]["table"] = t.label
        if not source.capabilities.metadata:
            table.omit("metadata unavailable")
        if not source.capabilities.profiles:
            table.omit("profiling unavailable")
            table.columns.clear()
        if t.kind == "view" and not source.capabilities.view_definitions:
            table.omit("view definition unavailable")
        labels[t.label] = table
        fields[t.label] = list(t.columns)
    _checks(labels, fields, list(scope.links), scope)
    measures.annotate(data, scope)
    if source.capabilities.metadata and source.capabilities.profiles:
        addresses.annotate(data, scope)
        for ident, relation in scope.relations.items():
            inventory.annotate(data[ident], relation, scope)
    return {ident: table.packet for ident, table in data.items()}


def _checks(
    data: dict[str, Table],
    tables: dict[str, list[str]],
    links: list[Link],
    scope: Scope | None = None,
) -> dict[str, Record]:
    if len(links) > _MAX_LINKS:
        for table in data.values():
            table.omit("relationship budget")
        return {name: t.packet for name, t in data.items()}
    edges = []
    outgoing = Counter()
    views = (
        {t.label for t in scope.relations.values() if t.kind == "view"}
        if scope
        else set()
    )
    inferred_children = set()
    inferred_parents = set()
    for i, link in enumerate(sorted(set(links))):
        if is_cancelled():
            raise InterruptedError("Documentation cancelled")
        child, _, parent, _ = link
        via_view = child in views or parent in views
        # A competing binding is still ambiguous if its recheck failed.
        # View projections cannot supply or displace an association's keys.
        if not via_view:
            outgoing[child] += 1
        edge = _edge(data, f"L{i}", link)
        if edge:
            edges.append(edge)
            if via_view:
                data[child].facts[edge.label]["view_link"] = True
            elif scope and link not in scope.declared:
                inferred_children.add(child)
                inferred_parents.add(parent)
    if scope:
        # Retain view edges for lineage and observations. Only annotate the
        # provenance needed to distinguish competing base-record roles.
        for edge in edges:
            child, _, parent, _ = edge.binding
            if edge.binding in scope.declared and (
                child in inferred_children or parent in inferred_parents
            ):
                data[child].facts[edge.label]["declared"] = True
    for name, table in data.items():
        child_keys = {
            e.binding[1]: e
            for e in edges
            if e.binding[0] == name and not table.facts[e.label].get("view_link")
        }
        if outgoing[name] == 2 and len(child_keys) == 2:
            a, b = child_keys.values()
            complete = [
                (x, y)
                for x, y in zip(a.parents, b.parents, strict=True)
                if x is not None and y is not None
            ]
            pair = dict(
                via=[a.label, b.label],
                complete_rows=len(complete),
                distinct_pairs=len(set(complete)),
                other_fields=sorted(set(tables[name]) - set(child_keys)),
            )
            table.facts["T"]["key_pair"] = pair
            if (
                not pair["other_fields"]
                and pair["distinct_pairs"] == len(complete) == len(a.parents)
                and len({name, a.binding[2], b.binding[2]}) == 3
            ):
                # Each link record is shared by the bridge and its parent.
                for edge, peer in ((a, b), (b, a)):
                    _, reference, parent, target = peer.binding
                    table.facts[edge.label]["bridge_peer"] = dict(
                        parent=parent, reference=reference, target=target
                    )
    _distributions(data, edges)
    add_checks(data, edges)
    return {name: t.packet for name, t in data.items()}
