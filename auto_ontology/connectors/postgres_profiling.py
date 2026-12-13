# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""PostgreSQL aggregate plans. Only bounded summaries leave the source."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from psycopg import sql

from auto_ontology.catalog.segments import Dimension, SegmentRequest
from auto_ontology.connectors.postgres_segments import segment_expressions
from auto_ontology.connectors.postgres_statistics import distribution


# COUNT(DISTINCT ...) needs an ordering operator. Avoid asking PostgreSQL to
# compare types like json, even for empty tables. Resolve domains to base
# types and account for varchar's binary coercion to text.
TABLE_SHAPE = sql.SQL("""
    SELECT transaction_timestamp(),
           jsonb_agg(jsonb_build_object(
               'name', a.attname,
               'data_type', format_type(a.atttypid, a.atttypmod),
               'kind', CASE
                   WHEN base.typname IN ('int2','int4','int8','numeric','float4','float8')
                        AND base.typnamespace = 'pg_catalog'::regnamespace THEN 'numeric'
                   WHEN base.oid = 'date'::regtype THEN 'date'
                   WHEN base.oid = 'timestamp'::regtype THEN 'timestamp'
                   WHEN base.oid = 'timestamptz'::regtype THEN 'timestamptz'
               END,
               'text_kind', CASE
                   WHEN base.oid IN ('text'::regtype, 'varchar'::regtype) THEN 'variable'
                   WHEN base.oid = 'bpchar'::regtype THEN 'padded'
               END,
               'comparable', base.typtype = 'e' OR base.oid = 'varchar'::regtype
                   OR EXISTS (
                       SELECT FROM pg_opclass op JOIN pg_am am ON am.oid = op.opcmethod
                       WHERE am.amname = 'btree' AND op.opcdefault AND op.opcintype = base.oid
                   )
           ) ORDER BY a.attnum)
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid
    JOIN pg_type typ ON typ.oid = a.atttypid
    JOIN pg_type base ON base.oid = coalesce(nullif(typ.typbasetype, 0), typ.oid)
    WHERE n.nspname = $1 AND c.relname = $2
      AND c.relkind IN ('r','p') AND NOT c.relispartition
      AND n.nspname <> 'information_schema' AND left(n.nspname, 3) <> 'pg_'
      AND has_schema_privilege(n.oid, 'USAGE')
      AND has_table_privilege(c.oid, 'SELECT')
      AND a.attnum > 0 AND NOT a.attisdropped
    GROUP BY c.oid
""")


@dataclass(frozen=True)
class ProfileField:
    column_id: str
    name: str
    data_type: str
    text_kind: str | None
    comparable: bool
    kind: str | None = None
    sentinels: dict[str, str] = field(default_factory=dict, repr=False)

    def counts(self, parameters: list[str]) -> sql.Composable:
        """One array per column keeps even wide tables below the target-list limit."""
        col = sql.Identifier(self.name)
        metrics = [sql.SQL("count(*) - count({})").format(col)]
        if self.comparable:
            metrics.append(sql.SQL("count(DISTINCT {})").format(col))
        if self.text_kind == "variable":
            metrics.extend(
                [
                    sql.SQL("count(*) FILTER (WHERE length({}) = 0)").format(col),
                    sql.SQL(
                        """count(*) FILTER (WHERE {}::text COLLATE "default" ~ '^[[:space:]]+$')"""
                    ).format(col),
                ]
            )
        elif self.text_kind == "padded":
            # The cast strips trailing padding. Only the combined blank count survives.
            metrics.append(
                sql.SQL(
                    """count(*) FILTER (WHERE {}::text COLLATE "default" ~ '^[[:space:]]*$')"""
                ).format(col)
            )
        if self.text_kind == "variable":
            for literal in self.sentinels.values():
                parameters.append(literal)
                metrics.append(
                    sql.SQL("count(*) FILTER (WHERE {} = {})").format(
                        col, sql.SQL("$" + str(len(parameters)))
                    )
                )
        return sql.SQL("ARRAY[{}]").format(sql.SQL(", ").join(metrics))

    def unpack(self, values: list[int]) -> dict[str, Any]:
        counts = iter(values)
        null_count = next(counts)
        unavailable = {}
        distinct = next(counts) if self.comparable else None
        if not self.comparable:
            unavailable["distinct_count"] = "unsupported_type"
        empty = whitespace = None
        if self.text_kind == "variable":
            empty, whitespace = next(counts), next(counts)
            blank = empty + whitespace
        else:
            padded = self.text_kind == "padded"
            blank = next(counts) if padded else 0
            unavailable["empty_count"] = unavailable["whitespace_count"] = (
                "fixed_width_padding" if padded else "non_text"
            )
        return dict(
            column_id=self.column_id,
            data_type=self.data_type,
            null_count=null_count,
            distinct_count=distinct,
            blank_count=blank,
            empty_count=empty,
            whitespace_count=whitespace,
            unavailable=unavailable,
            sentinel_counts={
                assertion_id: next(counts) if self.text_kind == "variable" else None
                for assertion_id in self.sentinels
            },
        )


def aggregate_query(
    relation: sql.Identifier,
    fields: list[ProfileField],
    *,
    mode: str,
    excluded: bool,
    statistics: bool,
    dimensions: dict[str, Dimension],
    requests: list[SegmentRequest],
) -> tuple[sql.Composable, tuple[str, ...], str | None]:
    """Share a single sample across all aggregates, including duplicate groups."""
    if mode not in ("full", "sampled") or not fields:
        raise ValueError("Invalid profiling population")
    projection = sql.SQL(", ").join(sql.Identifier(f.name) for f in fields)
    prefix = sql.SQL("")
    population = relation
    if mode == "sampled":
        prefix = sql.SQL(
            "WITH sampled AS MATERIALIZED (SELECT {} FROM {} LIMIT 1000) "
        ).format(projection, relation)
        population = sql.Identifier("sampled")

    reason = None
    if excluded:
        reason = "excluded_columns"
    elif not all(f.comparable for f in fields):
        reason = "unsupported_type"
    duplicate = sql.SQL("NULL::bigint")
    if reason is None:
        # GROUP BY groups NULLs together. A group of three contributes two copies.
        duplicate = sql.SQL(
            "(SELECT coalesce(sum(copies - 1), 0)::bigint FROM "
            "(SELECT count(*) AS copies FROM {} GROUP BY {} HAVING count(*) > 1) AS groups)"
        ).format(population, projection)

    unit_guard, segments = segment_expressions(population, fields, dimensions, requests)
    parameters: list[str] = []
    expressions = []
    for f in fields:
        counts = f.counts(parameters)
        if statistics:
            stats = distribution(
                sql.Identifier(f.name),
                population,
                kind=f.kind or f.text_kind,
                comparable=f.comparable,
                unit_guard=unit_guard,
            )
            counts = sql.SQL("jsonb_build_array({}, {})").format(counts, stats)
        expressions.append(counts)
    aggregates = sql.SQL(", ").join(expressions)
    query = prefix + sql.SQL("SELECT count(*), {}, {}, {} FROM {}").format(
        duplicate, segments, aggregates, population
    )
    return query, tuple(parameters), reason
