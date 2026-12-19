# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Bounded evidence about the rows behind a calculation.

Descriptions inferred before approval can call foreign keys quantities and
describe a many-to-many association as a lookup. Show the actual dependencies
beside those descriptions. Never treat an unapproved candidate as a link.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import logging
from typing import Any

from auto_ontology.connectors.base import SQLDatabase
from auto_ontology.dal import attributes, datasources, relationship_reviews
from auto_ontology.retrieval.text_to_sql.chat_sql import execute_chat_sql
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext
from auto_ontology.semantic import local_relationships

logger = logging.getLogger(__name__)

_MAX_TABLES = 16
_MAX_COLUMNS = 32
_MAX_CHARS = 12500
_MAX_ROWS = 20000
Row = dict[str, Any]


@dataclass
class _Profile:
    descriptions: dict[str, str] = field(default_factory=dict)
    uniform_ones: set[str] = field(default_factory=set)
    copied_from: dict[str, str] = field(default_factory=dict)


ProfileCache = dict[tuple[str, str], _Profile]


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _numeric(columns: list[Row]) -> list[str]:
    return [
        c["name"]
        for c in columns
        if str(c.get("data_type")).upper()
        in {"INTEGER", "REAL", "FLOAT", "NUMERIC", "DECIMAL", "INT"}
    ][:8]


def _profiles(
    connector: SQLDatabase,
    name: str,
    columns: list[Row],
    approved: list[tuple[str, str, str, list[str]]] | None = None,
) -> _Profile:
    """Aggregate-only diagnostics for numeric fields of a possible detail table.

    Use a bounded subquery. Never make a uniqueness or constancy claim from a
    prefix. No data values are returned to the caller, only shape and counts.
    """
    numeric = _numeric(columns)
    if not numeric:
        return _Profile()
    fields = ["COUNT(*)"]
    for col in numeric:
        q = "p." + _quote(col)
        fields += [
            f"COUNT({q})",
            f"COUNT(DISTINCT {q})",
            f"MIN({q} = 1)",
            f"MAX({q} != CAST({q} AS INTEGER))",
        ]

    def bounded(table: str, names: list[str]) -> str:
        projection = ", ".join("s." + _quote(n) for n in dict.fromkeys(names))
        return (
            f"(SELECT {projection} FROM main.{_quote(table)} s LIMIT {_MAX_ROWS + 1})"
        )

    comparisons = (approved or [])[:3]
    ctes = ["p AS " + bounded(name, numeric + [c[0] for c in comparisons])]
    joins = []
    matches = []
    fields.append("(SELECT COUNT(*) FROM p)")
    for i, (child, parent, key, measures) in enumerate(comparisons):
        alias = f"r{i}"
        ctes.append(f"{alias} AS " + bounded(parent, [key, *measures]))
        joins.append(f"LEFT JOIN {alias} ON p.{_quote(child)} = {alias}.{_quote(key)}")
        for col in numeric:
            for measure in measures:
                fields.append(
                    f"(SELECT COUNT(*) FROM {alias}) <= {_MAX_ROWS} AND "
                    f"COUNT(CASE WHEN p.{_quote(col)} = {alias}.{_quote(measure)} THEN 1 END) = COUNT(*)"
                )
                matches.append((col, f"{parent}.{measure}"))
    sql = f"WITH {', '.join(ctes)} SELECT {', '.join(fields)} FROM p {' '.join(joins)}"
    try:
        row = execute_chat_sql(
            connector, sql, kind="SQL review column profile", timeout_s=0.75
        ).iloc[0]
        total = int(row.iat[0])
        # LEFT JOIN preserves all rows. Extra matches would distort every count.
        if not 0 < total <= _MAX_ROWS or total != row.iat[1 + 4 * len(numeric)]:
            return _Profile()
        result = _Profile()
        varying_repeats = set()
        for i, col in enumerate(numeric):
            count, distinct, ones, fractional = row.iloc[1 + 4 * i : 5 + 4 * i]
            if 1 < distinct < total:
                varying_repeats.add(col)
            if count:
                shape = "fractional values" if fractional else "whole numbers"
                if ones and count == total:
                    shape = "one on every row"
                    result.uniform_ones.add(col)
                elif distinct == total:
                    shape += ", unique per row"
                result.descriptions[col] = (
                    f"{shape}, {int(distinct)} distinct in {total} rows"
                )
        for i, (col, origin) in enumerate(matches, start=2 + 4 * len(numeric)):
            if col in varying_repeats and row.iat[i]:
                result.copied_from.setdefault(col, origin)
        return result
    except Exception:
        # Source drift or a slow diagnostic does not authorize guessing a unit.
        logger.info("Numeric profile unavailable for SQL review")
        return _Profile()


@dataclass
class RelationshipMap:
    """Bounded catalog evidence scoped to one connector."""

    tables: dict[str, str] = field(default_factory=dict)
    identifiers: dict[str, str] = field(default_factory=dict)
    keys: set[tuple[str, str]] = field(default_factory=set)
    repeating: set[tuple[str, str]] = field(default_factory=set)
    references: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    measures: dict[tuple[str, str], str] = field(default_factory=dict)
    uniform_ones: set[tuple[str, str]] = field(default_factory=set)
    copied_from: dict[tuple[str, str], str] = field(default_factory=dict)

    def render(self) -> str:
        return "\n".join(self.tables.values())


def _description(row: Row) -> str:
    text = " ".join(str(row.get("description") or "").split())[:100]
    return ("certified: " if row.get("description_certified") else "") + text


def describe(
    table: Row,
    links: dict[str, str],
    parents: set[str],
    profiles: dict[str, str],
    *,
    compact: bool = False,
) -> str:
    columns = table.get("columns") or []
    name = table["name"]
    heading = f"{table.get('schema_name') or 'main'}.{name}"
    if len(links) >= 2:
        if len(links) == len(columns):
            heading += (
                " [association: one row per membership between the referenced entities]"
            )
        else:
            heading += (
                " [detail: relates multiple entities and carries additional fields]"
            )
    lines = [heading + " " + _description(table)]
    for col in columns[:_MAX_COLUMNS]:
        key = col["name"]
        if col.get("is_not_useful"):
            continue
        if key in links:
            hint = links[key]
        else:
            hint = (
                "referenced key"
                if key in parents
                else _description(col)[: 48 if compact else 100]
            )
            if key in profiles:
                hint = profiles[key] + ". " + hint
        lines.append(f"  {key} {col.get('data_type') or ''} {hint}".rstrip())
    return "\n".join(lines)


def neighborhood(
    ctx: ToolContext,
    connector: SQLDatabase,
    *,
    seeds: list[str] | None = None,
    profile_cache: ProfileCache | None = None,
    compact: bool = False,
) -> RelationshipMap:
    """Grow from the named tables in priority order, or all shown tables by default.

    Share a profile cache across lookups to bound diagnostics per question.
    """
    result = RelationshipMap()
    database = connector.database_name
    if (
        seeds == []
        or connector.dialect != "sqlite"
        or not database
        or not local_relationships.enabled(database)
    ):
        return result
    table_filter = getattr(connector, "table_filter", None)
    reviews = {r["child_id"]: r for r in relationship_reviews.list_reviews(database)}
    rows = []
    for edge in attributes.fetch_semantic_fk_join_groups(database):
        if not edge["use_in_join_paths"] or any(
            edge[k + "_schema_name"] != "main" for k in ("source", "target")
        ):
            continue
        if table_filter and any(
            not table_filter.keep(edge[side + "_table_name"])
            for side in ("source", "target")
        ):
            continue
        review = reviews.get(edge["source_column_id"])
        item = None
        if review:
            item = next(
                (
                    c
                    for c in review["candidates"]
                    if c["status"] == "approved"
                    and c["attribute_id"] == edge["target_attribute_id"]
                ),
                None,
            )
            if not item:
                continue
        rows.append((edge, item))
    if not rows:
        return result
    names = {
        r[side + "_table_name"]: r[side + "_table_id"]
        for r, _ in rows
        for side in ("source", "target")
    }
    if seeds is None:
        chosen = [n for n in sorted(names) if ctx.was_shown("main", n)]
    else:
        by_name = {n.lower(): n for n in names}
        chosen = list(
            dict.fromkeys(by_name[s.lower()] for s in seeds if s.lower() in by_name)
        )
    if not chosen:
        return result
    # Include the connected component for small catalogs, stopping at the table cap.
    while len(chosen) < _MAX_TABLES:
        near = set(chosen)
        for r, _ in rows:
            a, b = r["source_table_name"], r["target_table_name"]
            if a in near or b in near:
                chosen.extend(n for n in (a, b) if n not in chosen)
        if len(chosen) == len(near):
            break
    chosen = chosen[:_MAX_TABLES]
    tables = {
        t["name"]: t
        for t in datasources.fetch_tables_by_ids([names[n] for n in chosen])
        if t["database_name"] == database and t["schema_name"] == "main"
    }
    visible = {
        (n, c["name"])
        for n, t in tables.items()
        for c in t["columns"][:_MAX_COLUMNS]
        if not c.get("is_not_useful")
    }
    links: dict[str, dict[str, str]] = defaultdict(dict)
    parents: dict[str, set[str]] = defaultdict(set)
    approved: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for r, item in rows:
        a, x, b, y = (
            r[k]
            for k in (
                "source_table_name",
                "source_column_name",
                "target_table_name",
                "target_column_name",
            )
        )
        if (a, x) not in visible or (b, y) not in visible:
            continue
        source, target_key = (a.lower(), x.lower()), (b.lower(), y.lower())
        result.references[source] = target_key
        result.keys.update((source, target_key))
        parents[b].add(y)
        target = f"reference -> {b}.{y}"
        if item or r.get("is_declared_fk"):
            approved[a].append((x, b, y))
        if item:
            target += (
                f" ({item['non_null']} non-null, {item['distinct_values']} distinct)"
            )
            if item["distinct_values"] < item["non_null"]:
                result.repeating.add(source)
        links[a][x] = target
    budget = _MAX_CHARS
    cache = profile_cache if profile_cache is not None else {}
    metered = (
        ctx.cost_status is not None
        or ctx.can_run_queries is not None
        or callable(getattr(connector, "cost_status", None))
        or callable(getattr(connector, "can_run_queries", None))
    )

    def measures(table: str) -> list[Row]:
        return [
            c
            for c in tables[table]["columns"][:_MAX_COLUMNS]
            if (table, c["name"]) in visible
            and c["name"] not in links[table]
            and c["name"] not in parents[table]
        ]

    for n in chosen:
        t = tables.get(n)
        if not t:
            continue
        key = (database, n)
        if not metered and len(links[n]) >= 2 and key not in cache and len(cache) < 3:
            cache[key] = _profiles(
                connector,
                n,
                measures(n),
                [
                    (x, b, y, fields)
                    for x, b, y in approved[n]
                    if (fields := _numeric(measures(b)))
                ],
            )
        facts = cache.get(key, _Profile())
        line = describe(t, links[n], parents[n], facts.descriptions, compact=compact)
        if len(line) <= budget:
            result.tables[n] = line
            fields = [
                _quote(c["name"])
                for c in t["columns"][:_MAX_COLUMNS]
                if (n, c["name"]) in visible
            ]
            result.identifiers[n] = f"main.{_quote(n)} ({', '.join(fields)})"
            for col in t["columns"][:_MAX_COLUMNS]:
                field_name = col["name"]
                profile = facts.descriptions.get(field_name)
                if profile and (n, field_name) in visible:
                    pair = (n.lower(), field_name.lower())
                    if field_name in facts.uniform_ones:
                        result.uniform_ones.add(pair)
                    origin = facts.copied_from.get(field_name)
                    if origin and any(
                        origin == f"{b}.{c}"
                        for _, b, _ in approved[n]
                        for c in _numeric(measures(b))
                    ):
                        result.copied_from[pair] = origin
                    result.measures[n.lower(), field_name.lower()] = (
                        f"{profile}. {_description(col)}"
                    )
            budget -= len(line) + 1
    return result
