# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Independent PostgreSQL controls for metric version 3."""

from __future__ import annotations

from decimal import Decimal
from math import sqrt
import os
from typing import Any

import psycopg
import pytest

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.catalog.store.schemas import _table_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import profiling as jobs
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service.distributions import validate_numeric
from auto_ontology.ingestion_service.profiling import (
    execute_profile,
    read_profiles,
    submit_profile,
)


def _scan(
    source: PostgresDatabase, ddl: str, *, sampled: bool = False
) -> dict[str, dict[str, Any]]:
    with psycopg.connect(os.environ["CONNECTION_STRINGS"]) as db:
        db.execute(ddl)
    ingest_catalog(source)
    table = _table_ids_by_name(source.database_name)["public", "observations"]
    run = submit_profile(
        [table], mode="sampled" if sampled else "full", requester="test"
    )
    assert execute_profile(run) == "succeeded"
    (profile,) = read_profiles(run)
    assert profile["metric_version"] == 3
    return {c["name"]: c for c in profile["columns"]}


def test_numeric_distribution_and_exact_amounts(source: PostgresDatabase) -> None:
    cols = _scan(
        source,
        """
        CREATE TABLE observations(x double precision, constant int, amount numeric(30,2), unknown numeric);
        INSERT INTO observations VALUES
          (-2, 8, 9007199254740993.01, NULL), (0, 8, 9007199254740993.03, NULL),
          (2, 8, NULL, NULL), (4, 8, NULL, NULL), (NULL, NULL, NULL, NULL);
    """,
    )
    numeric = cols["x"]["statistics"]["numeric"]
    assert numeric["finite_count"] == 4 and numeric["non_finite_count"] == 0
    assert numeric["zero_count"] == numeric["negative_count"] == 1
    assert numeric["zero_percentage"] == numeric["negative_percentage"] == 25
    for key, expected in dict(
        min=-2, max=4, sum=4, mean=1, median=1, variance_pop=5, stddev_pop=sqrt(5)
    ).items():
        assert float(numeric[key]) == pytest.approx(expected, rel=1e-9, abs=1e-9)
    control = source.execute("""
        SELECT percentile_cont(ARRAY[0.05,0.25,0.5,0.75,0.95]) WITHIN GROUP (ORDER BY x)
        FROM observations
    """).iloc[0, 0]
    for p, value in zip(("p05", "p25", "p50", "p75", "p95"), control, strict=True):
        assert float(numeric[p]) == pytest.approx(value, rel=1e-9, abs=1e-9)
    assert numeric["p50"] == numeric["median"]
    bins = numeric["histogram"]
    assert [b["count"] for b in bins] == [1, 0, 0, 1, 0, 0, 1, 0, 0, 1]
    for i, b in enumerate(bins):
        assert Decimal(b["lower"]) == -2 + Decimal("0.6") * i
        assert Decimal(b["upper"]) == -2 + Decimal("0.6") * (i + 1)
        assert b["upper_inclusive"] == (i == 9)
        assert b["percentage"] == 25 * b["count"]
    (constant,) = cols["constant"]["statistics"]["numeric"]["histogram"]
    assert constant["count"] == 4 and constant["percentage"] == 100
    money = cols["amount"]["statistics"]["numeric"]
    assert money["sum"] == "18014398509481986.04"
    assert Decimal(money["median"]) == Decimal("9007199254740993.02")
    missing = cols["unknown"]["statistics"]["numeric"]
    assert missing["sum"] is missing["zero_percentage"] is None
    assert (
        missing["histogram"] == []
        and missing["unavailable_reason"] == "no_finite_values"
    )


def test_full_scan_detects_rare_outlier(source: PostgresDatabase) -> None:
    full = _scan(
        source,
        """
        CREATE TABLE observations AS
        SELECT i AS x, 42 AS constant FROM generate_series(1,1000) i
        UNION ALL VALUES (1000000,42)
    """,
    )
    assert full["x"]["statistics"]["numeric"]["outliers"]["count"] == 1
    assert (
        full["constant"]["statistics"]["numeric"]["outliers"]["unavailable_reason"]
        == "zero_iqr"
    )
    sample = _scan(source, "SELECT 1", sampled=True)
    assert sample["x"]["statistics"]["numeric"]["outliers"]["count"] == 0


def test_each_bin_against_independent_decimal_ranges(source: PostgresDatabase) -> None:
    cols = _scan(
        source,
        """
        CREATE TABLE observations AS
          SELECT -0.05::numeric + i * 0.01 AS amount
          FROM generate_series(0, 10) i, LATERAL generate_series(0, i) copies
          UNION ALL VALUES (NULL::numeric), ('NaN'), ('Infinity'), ('-Infinity');
        """,
    )
    stats = cols["amount"]["statistics"]["numeric"]
    assert stats["finite_count"] == 66 and stats["non_finite_count"] == 3
    with psycopg.connect(os.environ["CONNECTION_STRINGS"]) as db:
        counts = db.execute("""
            SELECT count(amount) FROM generate_series(-5, 4) i
            LEFT JOIN observations ON amount >= i * 0.01
              AND (amount < (i + 1) * 0.01 OR (i = 4 AND amount = 0.05))
            GROUP BY i ORDER BY i
        """).fetchall()
    assert [b["count"] for b in stats["histogram"]] == [n for (n,) in counts]


def test_non_finite_and_bin_validation(source: PostgresDatabase) -> None:
    cols = _scan(
        source,
        """
        CREATE TABLE observations AS SELECT x, x::numeric AS exact FROM
        (VALUES ('Infinity'::float8), ('-Infinity'), ('NaN'), (NULL), (0), (-4), (4)) v(x);
    """,
    )
    for col in cols.values():
        stats = col["statistics"]["numeric"]
        assert stats["finite_count"] == stats["non_finite_count"] == 3
        assert Decimal(stats["sum"]) == Decimal(stats["mean"]) == 0
        assert sum(b["count"] for b in stats["histogram"]) == 3
        raw = jobs.column_counts(col["run_id"], col["table_id"])[0]["statistics"][
            "numeric"
        ]
        for bad in ([3], [1, -1, 2] + [0] * 6 + [1], [1] * 10, [0] * 10):
            with pytest.raises(ValueError, match="Inconsistent"):
                validate_numeric(dict(raw, bin_counts=bad), 6)


def test_patterns_and_anonymous_frequencies(source: PostgresDatabase) -> None:
    cols = _scan(
        source,
        r"""
        CREATE TABLE observations(value text);
        INSERT INTO observations VALUES ('AbC'), ('abc45'), ('ABC'), ('123'), (E'\tZ '), (''), (NULL);
    """,
    )
    text = cols["value"]["statistics"]["text"]
    assert (text["min_length"], text["max_length"]) == (0, 5)
    assert text["mean_length"] == pytest.approx(17 / 6)
    assert text["leading_whitespace"] == text["trailing_whitespace"] == 1
    assert text["uppercase"] == 2 and text["lowercase"] == text["mixed_case"] == 1
    assert text["digits_only"] == text["letters_then_digits"] == 1
    assert text["percentages"]["digits_only"] == pytest.approx(100 / 6)


def test_ties_and_category_limit(source: PostgresDatabase) -> None:
    cols = _scan(
        source,
        """
        CREATE TABLE observations AS SELECT
          CASE WHEN i<100 THEN 'canary-red' WHEN i<200 THEN 'canary-blue'
               WHEN i<202 THEN 'boundary' WHEN i=202 THEN 'rare' END AS label,
          i % 25 AS ok, i % 26 AS too_many FROM generate_series(0,203) i;
    """,
    )
    col = cols["label"]
    cat = col["statistics"]["category"]
    assert cat["ranked_counts"] == [100, 100, 2, 1]
    assert cat["denominator"] == 203 and cat["below_one_percent"] == 2
    assert cat["largest_share"] == 100 / 203
    assert sum(cat["percentages"]) == pytest.approx(100)
    assert len(cols["ok"]["statistics"]["category"]["ranked_counts"]) == 25
    assert cols["too_many"]["statistics"]["unavailable"]["category"] == "category_limit"
    assert "canary" not in str(jobs.column_counts(col["run_id"], col["table_id"]))


def test_utc_and_local_calendar_gaps(source: PostgresDatabase) -> None:
    cols = _scan(
        source,
        """
        CREATE TABLE observations(d date, local_stamp timestamp, instant timestamptz);
        INSERT INTO observations VALUES
            ('2024-01-31','2024-01-31 23:00','2024-02-01 01:00+02'),
            ('2024-02-02','2024-02-02 01:00','2024-02-02 01:00+00'),
            ('2024-02-02','2024-02-02 01:00','2024-02-02 01:00+00'),
            (NULL,NULL,NULL);
    """,
    )
    for name, col in cols.items():
        stats = col["statistics"]["temporal"]
        assert stats["time_basis"] == ("UTC" if name == "instant" else "source_local")
        assert stats["earliest"].startswith("2024-01-31")
        assert stats["latest"].startswith("2024-02-02")
        assert stats["span_seconds"] == (48 if name == "d" else 26) * 3600
        assert stats["observed_days"] == 2 and stats["gap_count"] == 1
        assert stats["gaps"] == [
            {"first_day": "2024-02-01", "last_day": "2024-02-01", "missing_days": 1}
        ]


def test_bounded_gaps_and_sample(source: PostgresDatabase) -> None:
    cols = _scan(
        source,
        """
        CREATE TABLE observations AS SELECT
        CASE WHEN i < 100 THEN current_date + i*2 ELSE NULL END d,
        CASE WHEN i < 1000 THEN i ELSE 999999 END x FROM generate_series(0,1199) i
    """,
        sampled=True,
    )
    stats = cols["d"]["statistics"]["temporal"]
    assert stats["future_count"] == stats["future_percentage"] == 99
    assert stats["unobserved_days"] == stats["gap_count"] == 99
    assert len(stats["gaps"]) == 25 and stats["gaps_truncated"]
    num = cols["x"]["statistics"]["numeric"]
    assert num["finite_count"] == 1000 and Decimal(num["max"]) == 999
    assert sum(b["count"] for b in num["histogram"]) == 1000


def test_version_two_request_remains_count_only(source: PostgresDatabase) -> None:
    table = _table_ids_by_name(source.database_name)["public", "parent"]
    run = submit_profile([table], requester="test")
    store().query_write(
        s.profiling_run.update()
        .where(s.profiling_run.c.id == run)
        .values(metric_version=2)
    )
    assert execute_profile(run) == "succeeded"
    (before,) = read_profiles(run)
    assert all(
        c["statistics"] is None and c["distinct_count"] == 1 for c in before["columns"]
    )
