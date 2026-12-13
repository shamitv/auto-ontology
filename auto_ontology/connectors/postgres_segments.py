# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Question-scoped, anonymous group statistics in the table's own snapshot."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from psycopg import sql

from auto_ontology.catalog.segments import (
    Dimension,
    SegmentRequest,
    UNIT_ROLES,
    UNIT_NAMES,
)
from auto_ontology.connectors.postgres_statistics import (
    finite_numeric,
    numeric_input,
    numeric_query,
)

if TYPE_CHECKING:
    from auto_ontology.connectors.postgres_profiling import ProfileField


GROUP_LIMIT = 100


def _usable(field: ProfileField) -> sql.Composable:
    col = sql.Identifier(field.name)
    if field.text_kind:
        return sql.SQL(
            """({0} IS NOT NULL AND {0}::text COLLATE "default" !~ '^[[:space:]]*$')"""
        ).format(col)
    if field.kind in ("date", "timestamp", "timestamptz"):
        return sql.SQL("({0} IS NOT NULL AND isfinite({0}))").format(col)
    if field.kind == "numeric":
        return finite_numeric(col)
    return sql.SQL("{} IS NOT NULL").format(col)


def _single_unit(field: ProfileField) -> sql.Composable:
    if not field.comparable:
        return sql.SQL("false")
    return sql.SQL(
        "(count(*) = 0 OR (count(DISTINCT {}) = 1 AND bool_and({})))"
    ).format(sql.Identifier(field.name), _usable(field))


def _breakdown(
    population: sql.Composable,
    request: SegmentRequest,
    fields: dict[str, ProfileField],
    dimensions: dict[str, Dimension],
    ids: tuple[str, ...],
) -> sql.Composable:
    measure = fields[request.measure_id]
    if measure.kind != "numeric":
        raise ValueError("A segment measure must be numeric")
    projections = [numeric_input(sql.Identifier(measure.name))]
    keys = []
    descriptors = []
    time_basis = "snapshot"
    for i, column_id in enumerate(ids):
        dimension = dimensions[column_id]
        field = fields[column_id]
        if not field.comparable:
            raise ValueError("Unsupported segment dimension")
        col = sql.Identifier(field.name)
        if dimension.role == "period":
            if field.kind not in ("date", "timestamp", "timestamptz"):
                raise ValueError("Periods require date or timestamp fields")
            time_basis = "UTC" if field.kind == "timestamptz" else "source_local"
            local = (
                sql.SQL("({} AT TIME ZONE 'UTC')").format(col)
                if time_basis == "UTC"
                else col
            )
            expr = sql.SQL("date_trunc({}, {}::timestamp)::date").format(
                sql.Literal(request.period_grain), local
            )
            key = "period_start"
        else:
            # Opaque ordinals are comparable across periods in this snapshot
            # only. Never store a source value, hash or reversible label.
            expr = sql.SQL("dense_rank() OVER (ORDER BY {})").format(col)
            key = f"d{i}"
        projections.append(sql.SQL("{} AS {}").format(expr, sql.Identifier(key)))
        keys.append(key)
        descriptors.append(
            dict(
                column_id=column_id,
                role=dimension.role,
                key=key,
                assertion_id=dimension.assertion_id,
                date_role=dimension.date_role,
            )
        )

    predicates = sql.SQL(" AND ").join(_usable(fields[c]) for c in ids)
    names = sql.SQL(", ").join(map(sql.Identifier, keys))
    stats = numeric_query(sql.SQL("SELECT * FROM qualifying"), tuple(keys))
    metadata = dict(
        measure_id=measure.column_id,
        dimensions=descriptors,
        time_basis=time_basis,
        period_grain=request.period_grain if "period_start" in keys else None,
        question_ref=request.question_ref,
    )
    return sql.SQL("""(
        WITH qualifying AS MATERIALIZED (
            SELECT {projections} FROM {population} WHERE {predicates}
        ), sizes AS (
            SELECT count(*) AS n FROM qualifying GROUP BY {names}
        )
        SELECT {metadata}::jsonb || jsonb_build_object(
           'included_count', coalesce(sum(n), 0), 'group_count', count(*),
           'unavailable_reason', CASE WHEN count(*) > {limit} THEN 'group_limit'
                                      WHEN count(*) = 0 THEN 'no_eligible_rows' END,
           'groups', CASE WHEN count(*) BETWEEN 1 AND {limit} THEN
              (SELECT jsonb_agg(g ORDER BY {names}) FROM ({stats}) g)
              ELSE '[]'::jsonb END
        ) FROM sizes
    )""").format(
        projections=sql.SQL(", ").join(projections),
        population=population,
        predicates=predicates,
        names=names,
        metadata=sql.Literal(json.dumps(metadata)),
        limit=sql.Literal(GROUP_LIMIT),
        stats=stats,
    )


def segment_expressions(
    population: sql.Composable,
    columns: list[ProfileField],
    dimensions: dict[str, Dimension],
    requests: list[SegmentRequest],
) -> tuple[sql.Composable, sql.Composable]:
    fields = {f.column_id: f for f in columns}
    units = tuple(sorted(c for c, dim in dimensions.items() if dim.role in UNIT_ROLES))
    # Also veto unreviewed, conventionally named units when they are mixed.
    # Only approved dimensions can be used to group.
    guards = set(units) | {f.column_id for f in columns if f.name.lower() in UNIT_NAMES}
    guard = (
        sql.SQL(" AND ").join(
            _single_unit(fields[c]) if c in fields else sql.SQL("false")
            for c in sorted(guards)
        )
        if guards
        else sql.SQL("true")
    )
    if requests and (guards != set(units) or not guards.issubset(fields)):
        raise ValueError("Resolve currency and unit bindings before segmenting")
    results = []
    for request in requests:
        individual = [(c,) for c in request.dimension_ids]
        if request.question_ref and len(request.dimension_ids) > 1:
            individual.append(tuple(request.dimension_ids))
        seen = set()
        for selection in individual:
            # Units are mandatory partitions even for a single-dimension query.
            ids = tuple(dict.fromkeys((*selection, *units)))
            if frozenset(ids) in seen:
                continue
            seen.add(frozenset(ids))
            results.append(_breakdown(population, request, fields, dimensions, ids))
    return guard, sql.SQL("jsonb_build_array({})").format(sql.SQL(", ").join(results))
