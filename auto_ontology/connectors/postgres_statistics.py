# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""SQL expressions for bounded distribution summaries, never category labels."""

from __future__ import annotations

from psycopg import sql

CATEGORY_LIMIT = 25
GAP_LIMIT = 25
BIN_COUNT = 10
PERCENTILES = (5, 25, 50, 75, 95)

# Count mutually exclusive case classes only for strings with cased letters.
TEXT_PATTERNS = {
    "leading_whitespace": "^[[:space:]]",
    "trailing_whitespace": "[[:space:]]$",
    "uppercase": "^[^[:lower:]]*[[:upper:]][^[:lower:]]*$",
    "lowercase": "^[^[:upper:]]*[[:lower:]][^[:upper:]]*$",
    "mixed_case": "[[:upper:]].*[[:lower:]]|[[:lower:]].*[[:upper:]]",
    "digits_only": "^[[:digit:]]+$",
    "letters_then_digits": "^[[:alpha:]]+[[:digit:]]+$",
}


def _text(col: sql.Identifier) -> sql.Composable:
    value = sql.SQL('({}::text COLLATE "default")').format(col)
    patterns = sql.SQL(", ").join(
        sql.SQL("{}, count(*) FILTER (WHERE {} ~ {})").format(
            sql.Literal(name), value, sql.Literal(regex)
        )
        for name, regex in TEXT_PATTERNS.items()
    )
    return sql.SQL("""
        jsonb_build_object(
            'min_length', min(length({v})), 'mean_length', avg(length({v})),
            'max_length', max(length({v})), {patterns}
        )
    """).format(v=value, patterns=patterns)


def _frequencies(col: sql.Identifier, population: sql.Composable) -> sql.Composable:
    # The existing distinct aggregate guards the subplan. Ties yield identical
    # counts without ordering or exporting the underlying labels.
    return sql.SQL("""
        CASE WHEN count(DISTINCT {col}) BETWEEN 1 AND {limit} THEN (
            SELECT jsonb_agg(frequency ORDER BY frequency DESC)
            FROM (SELECT count(*) AS frequency FROM {population}
                  WHERE {col} IS NOT NULL GROUP BY {col} LIMIT {limit}) ranked
        ) END
    """).format(col=col, population=population, limit=sql.Literal(CATEGORY_LIMIT))


def _temporal(
    col: sql.Identifier, kind: str, population: sql.Composable
) -> sql.Composable:
    # Only timestamptz represents an instant. Never shift a local business date.
    v = sql.SQL("({} AT TIME ZONE 'UTC')").format(col) if kind == "timestamptz" else col
    now = {
        "date": sql.SQL("current_date"),
        "timestamp": sql.SQL("localtimestamp"),
        "timestamptz": sql.SQL("transaction_timestamp() AT TIME ZONE 'UTC'"),
    }[kind]
    span = (
        sql.SQL("(max(v) - min(v))::bigint * 86400")
        if kind == "date"
        else sql.SQL("extract(epoch FROM (max(v) - min(v)))")
    )
    return sql.SQL("""(
        WITH observed AS (
            SELECT {v} AS v FROM {population} WHERE isfinite({col})
        ), days AS (
            SELECT DISTINCT v::date AS d FROM observed
        ), ordered AS (
            SELECT d, lag(d) OVER (ORDER BY d) AS prior FROM days
        ), gaps AS (
            SELECT prior + 1 AS first_day, d - 1 AS last_day, d - prior - 1 AS missing_days
            FROM ordered WHERE d - prior > 1
        )
        SELECT jsonb_build_object(
            'time_basis', {basis}, 'finite_count', count(*),
            'earliest', min(v), 'latest', max(v), 'span_seconds', {span},
            'future_count', count(*) FILTER (WHERE v > {now}),
            'observed_days', (SELECT count(*) FROM days),
            'gap_count', (SELECT count(*) FROM gaps),
            'unobserved_days', (SELECT coalesce(sum(missing_days), 0) FROM gaps),
            'gaps', (SELECT coalesce(jsonb_agg(g ORDER BY g.first_day), '[]'::jsonb)
                     FROM (SELECT * FROM gaps ORDER BY first_day LIMIT {limit}) g)
        ) FROM observed
    )""").format(
        v=v,
        col=col,
        population=population,
        now=now,
        span=span,
        basis=sql.Literal("UTC" if kind == "timestamptz" else "source_local"),
        limit=sql.Literal(GAP_LIMIT),
    )


def finite_numeric(col: sql.Identifier) -> sql.Composable:
    """Use the same eligibility rule for measures and numeric dimension keys."""
    return sql.SQL(
        "({0} IS NOT NULL AND {0}::text NOT IN ('NaN', 'Infinity', '-Infinity'))"
    ).format(col)


def numeric_input(col: sql.Identifier) -> sql.Composable:
    """Keep decimal and integer arithmetic exact. Reject infinities before conversion."""
    return sql.SQL("""
        {col} IS NOT NULL AS present,
        CASE WHEN {finite} THEN {col}::text::numeric END AS v
    """).format(col=col, finite=finite_numeric(col))


def _percentile(percent: int) -> sql.Composable:
    # PostgreSQL percentile_cont coerces numeric to float8. Interpolate at
    # the same zero-based ranks using numeric throughout, including the weight.
    return sql.SQL("""
        {name}, (
            max(v) FILTER (WHERE pos = floor((n - 1) * {p} / 100.0))
                * (1 - mod((count(v) - 1) * {p}, 100) / 100.0)
          + max(v) FILTER (WHERE pos = ceil((n - 1) * {p} / 100.0))
                * (mod((count(v) - 1) * {p}, 100) / 100.0)
        )::text
    """).format(name=sql.Literal(f"p{percent:02d}"), p=sql.Literal(percent))


def numeric_query(inputs: sql.Composable, keys: tuple[str, ...] = ()) -> sql.Composable:
    """Summarize v and present, partitioning by all supplied grouping keys."""
    names = sql.SQL(", ").join(map(sql.Identifier, keys))
    partitions = sql.SQL("PARTITION BY {}").format(names) if keys else sql.SQL("")
    group = sql.SQL(" GROUP BY {}").format(names) if keys else sql.SQL("")
    leading = (
        names + sql.SQL(", count(*) AS population_count, ") if keys else sql.SQL("")
    )
    bins = sql.SQL(", ").join(
        sql.SQL("count(*) FILTER (WHERE bucket = {})").format(sql.Literal(i))
        for i in range(1, BIN_COUNT + 1)
    )
    return sql.SQL("""
        WITH ranked AS (
            SELECT *, min(v) OVER w AS lo, max(v) OVER w AS hi,
                   count(v) OVER w AS n, row_number() OVER (w ORDER BY v NULLS LAST) - 1 AS pos
            FROM ({inputs}) observations WINDOW w AS ({partitions})
        ), buckets AS (
            SELECT *, CASE WHEN v IS NULL THEN NULL WHEN hi = lo THEN 1
                           ELSE least({size}, width_bucket(v, lo, hi, {size})) END AS bucket
            FROM ranked
        )
        SELECT {leading}jsonb_build_object(
            'finite_count', count(v),
            'non_finite_count', count(*) FILTER (WHERE present AND v IS NULL),
            'negative_count', count(*) FILTER (WHERE v < 0),
            'zero_count', count(*) FILTER (WHERE v = 0),
            'min', min(v)::text, 'max', max(v)::text, 'sum', sum(v)::text,
            'mean', avg(v)::text, 'variance_pop', var_pop(v)::text,
            'stddev_pop', stddev_pop(v)::text,
            'bin_counts', CASE WHEN count(v) = 0 THEN ARRAY[]::bigint[]
                               WHEN min(v) = max(v) THEN ARRAY[count(v)]
                               ELSE ARRAY[{bins}] END,
            {percentiles}
        ) AS numeric_stats FROM buckets {group}
    """).format(
        inputs=inputs,
        partitions=partitions,
        leading=leading,
        group=group,
        size=sql.Literal(BIN_COUNT),
        bins=bins,
        percentiles=sql.SQL(", ").join(_percentile(p) for p in PERCENTILES),
    )


def _with_outliers(inputs: sql.Composable) -> sql.Composable:
    """Count tails on the same population as the exact interpolated quartiles."""
    return sql.SQL("""
        WITH measured AS MATERIALIZED ({inputs}),
        quartiles AS (SELECT numeric_stats AS stats FROM ({stats}) summary),
        bounds AS (
            SELECT stats, (stats->>'p25')::numeric AS q1, (stats->>'p75')::numeric AS q3
            FROM quartiles
        )
        SELECT stats || jsonb_build_object('outliers', jsonb_build_object(
            'version', 1, 'iqr_multiplier', '1.5',
            'unavailable_reason', CASE WHEN (stats->>'finite_count')::bigint < 4
                THEN 'too_few_finite' WHEN q1 = q3 THEN 'zero_iqr' END,
            'count', CASE WHEN (stats->>'finite_count')::bigint >= 4 AND q1 < q3
                THEN (SELECT count(*) FROM measured
                      WHERE v < q1 - 1.5 * (q3-q1) OR v > q3 + 1.5 * (q3-q1)) END
        )) FROM bounds
    """).format(inputs=inputs, stats=numeric_query(sql.SQL("SELECT * FROM measured")))


def distribution(
    col: sql.Identifier,
    population: sql.Composable,
    *,
    kind: str | None,
    comparable: bool,
    unit_guard: sql.Composable,
) -> sql.Composable:
    """Build a single bounded payload per column alongside its basic counts."""
    measures = [sql.SQL("'kind', {}::text").format(sql.Literal(kind))]
    if comparable:
        measures.append(
            sql.SQL("'frequencies', {}").format(_frequencies(col, population))
        )
    if kind == "numeric":
        inputs = sql.SQL("SELECT {} FROM {}").format(numeric_input(col), population)
        # PostgreSQL evaluates the scalar distribution subquery only for a
        # compatible population. Physical sign counts do not require addition.
        measures.append(
            sql.SQL("""
            'numeric', CASE WHEN {guard} THEN ({summary}) ELSE (
                SELECT jsonb_build_object(
                    'unavailable_reason', 'mixed_or_missing_units',
                    'finite_count', count(v),
                    'non_finite_count', count(*) FILTER (WHERE present AND v IS NULL),
                    'negative_count', count(*) FILTER (WHERE v < 0),
                    'zero_count', count(*) FILTER (WHERE v = 0)
                ) FROM ({inputs}) physical
            ) END
        """).format(guard=unit_guard, summary=_with_outliers(inputs), inputs=inputs)
        )
    elif kind in ("variable", "padded"):
        measures.append(sql.SQL("'text', {}").format(_text(col)))
    elif kind in ("date", "timestamp", "timestamptz"):
        measures.append(
            sql.SQL("'temporal', {}").format(_temporal(col, kind, population))
        )
    return sql.SQL("jsonb_build_object({})").format(sql.SQL(", ").join(measures))
