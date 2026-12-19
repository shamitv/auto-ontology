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
ProfileCache = dict[tuple[str, str], dict[str, str]]


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _profiles(connector: SQLDatabase, name: str, columns: list[Row]) -> dict[str, str]:
    """Aggregate-only diagnostics for numeric fields of a possible detail table.

    Use a bounded subquery. Never make a uniqueness or constancy claim from a
    prefix. No data values are returned to the caller, only shape and counts.
    """
    numeric = [
        c["name"]
        for c in columns
        if str(c.get("data_type")).upper()
        in {"INTEGER", "REAL", "FLOAT", "NUMERIC", "DECIMAL", "INT"}
    ][:8]
    if not numeric:
        return {}
    fields = ["COUNT(*)"]
    for col in numeric:
        q = "p." + _quote(col)
        fields += [
            f"COUNT({q})",
            f"COUNT(DISTINCT {q})",
            f"MIN({q} = 1)",
            f"MAX({q} != CAST({q} AS INTEGER))",
        ]
    sql = (
        f"SELECT {', '.join(fields)} FROM (SELECT * FROM main.{_quote(name)} "
        f"LIMIT {_MAX_ROWS + 1}) p"
    )
    try:
        row = execute_chat_sql(
            connector, sql, kind="SQL review column profile", timeout_s=0.75
        ).iloc[0]
        total = int(row.iat[0])
        if not 0 < total <= _MAX_ROWS:
            return {}
        result = {}
        for i, col in enumerate(numeric):
            count, distinct, ones, fractional = row.iloc[1 + 4 * i : 5 + 4 * i]
            if count:
                shape = "fractional values" if fractional else "whole numbers"
                if ones and count == total:
                    shape = "one on every row"
                elif distinct == total:
                    shape += ", unique per row"
                result[col] = f"{shape}, {int(distinct)} distinct in {total} rows"
        return result
    except Exception:
        # Source drift or a slow diagnostic does not authorize guessing a unit.
        logger.info("Numeric profile unavailable for SQL review")
        return {}


@dataclass
class RelationshipMap:
    """Bounded catalog evidence scoped to one connector."""

    tables: dict[str, str] = field(default_factory=dict)
    keys: set[tuple[str, str]] = field(default_factory=set)
    repeating: set[tuple[str, str]] = field(default_factory=set)
    references: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    measures: dict[tuple[str, str], str] = field(default_factory=dict)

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
    for n in chosen:
        t = tables.get(n)
        if not t:
            continue
        key = (database, n)
        if not metered and len(links[n]) >= 2 and key not in cache and len(cache) < 3:
            cache[key] = _profiles(
                connector,
                n,
                [
                    c
                    for c in t["columns"][:_MAX_COLUMNS]
                    if (n, c["name"]) in visible
                    and c["name"] not in links[n]
                    and c["name"] not in parents[n]
                ],
            )
        line = describe(t, links[n], parents[n], cache.get(key, {}), compact=compact)
        if len(line) <= budget:
            result.tables[n] = line
            for col in t["columns"][:_MAX_COLUMNS]:
                field_name = col["name"]
                profile = cache.get(key, {}).get(field_name)
                if profile and (n, field_name) in visible:
                    result.measures[n.lower(), field_name.lower()] = (
                        f"{profile}. {_description(col)}"
                    )
            budget -= len(line) + 1
    return result
