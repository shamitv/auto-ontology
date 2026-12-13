# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""In-snapshot segmentation with anonymous, unit-consistent breakdowns."""

from __future__ import annotations

from decimal import Decimal
import os
from typing import Any

import psycopg
import pytest
from sqlalchemy import select

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.catalog.store.provenance import (
    SourceProperties,
    record_source_assertion,
)
from auto_ontology.catalog.store.schemas import _table_ids_by_name, _column_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling as worker


def _fixture(
    source: PostgresDatabase, ddl: str, roles: dict[str, str]
) -> tuple[str, dict[str, str]]:
    with psycopg.connect(os.environ["CONNECTION_STRINGS"]) as db:
        db.execute(ddl)
    ingest_catalog(source)
    table = _table_ids_by_name(source.database_name)["public", "sales"]
    columns = {
        name: cid
        for (_, t, name), cid in _column_ids_by_name(source.database_name).items()
        if t == "sales"
    }
    for name, role in roles.items():
        record_source_assertion(
            table,
            column_id=columns[name],
            origin="approved_document",
            source="transaction manual",
            revision="1",
            properties=SourceProperties(
                dimension_role=role, date_role="trading" if role == "period" else None
            ),
        )
    return table, columns


def _scan(
    table: str,
    cols: dict[str, str],
    names: list[str],
    *,
    question: str | None = None,
    sampled: bool = False,
) -> dict[str, Any]:
    request = worker.SegmentRequest(
        table_id=table,
        measure_id=cols["amount"],
        dimension_ids=[cols[name] for name in names],
        question_ref=question,
    )
    run = worker.submit_profile(
        [table],
        requester="test",
        mode="sampled" if sampled else "full",
        segments=[request],
    )
    assert worker.execute_profile(run) == "succeeded", worker.read_profiles(run)
    (row,) = worker.read_profiles(run)
    return row


def test_opposite_changes_with_flat_combined_average(source: PostgresDatabase) -> None:
    table, cols = _fixture(
        source,
        """
        CREATE TABLE sales (origin text, trading_date date, amount numeric(12,2));
        INSERT INTO sales VALUES
          ('source-canary-A','2025-01-31',10), ('source-canary-B','2025-01-31',30),
          ('source-canary-A','2025-02-01',30), ('source-canary-B','2025-02-01',10);
    """,
        {"origin": "source", "trading_date": "period"},
    )
    row = _scan(table, cols, ["origin", "trading_date"], question="source-by-month")
    by_source, periods, combined = row["segments"]
    assert by_source["group_count"] == 2
    assert [Decimal(g["numeric"]["mean"]) for g in periods["groups"]] == [20, 20]
    assert Decimal(periods["groups"][1]["mean_change"]) == 0
    assert combined["time_basis"] == "source_local"
    assert combined["dimensions"][1]["date_role"] == "trading"
    assert combined["population_count"] == combined["included_count"] == 4
    assert combined["excluded_count"] == 0
    changes = [g for g in combined["groups"] if g["period_start"] == "2025-02-01"]
    assert {Decimal(g["mean_change"]) for g in changes} == {Decimal(20), Decimal(-20)}
    assert {g["previous_period_start"] for g in changes} == {"2025-01-01"}
    assert all(sum(b["count"] for b in g["numeric"]["histogram"]) == 1 for g in changes)
    stored = store().query_read(
        select(s.table_profile).where(s.table_profile.c.run_id == row["run_id"])
    )
    assert "source-canary" not in str(stored)
    assert len(_scan(table, cols, ["origin", "trading_date"])["segments"]) == 2


def test_utc_months_skip_invalid_dimensions_and_preserve_gaps(
    source: PostgresDatabase,
) -> None:
    table, cols = _fixture(
        source,
        """
        CREATE TABLE sales (site numeric, stamp timestamptz, amount numeric);
        INSERT INTO sales VALUES
          (7, '2025-02-01 01:00+02', 5), (7, '2025-03-01 00:00+00', 9),
          ('NaN', '2025-02-11', 100), ('Infinity', '2025-02-12', 200),
          (7, 'infinity', 300), (7, NULL, 400);
        """,
        {"site": "location", "stamp": "period"},
    )
    row = _scan(table, cols, ["stamp", "site"], question="monthly-location")
    periods, sites, combined = row["segments"]
    assert periods["excluded_count"] == sites["excluded_count"] == 2
    assert combined["excluded_count"] == 4 and combined["time_basis"] == "UTC"
    jan, mar = combined["groups"]
    assert jan["period_start"] == mar["previous_period_start"] == "2025-01-01"
    assert mar["period_start"] == "2025-03-01"
    assert jan["mean_change"] is None and Decimal(mar["mean_change"]) == 4


def test_partition_units_and_report_exclusions(source: PostgresDatabase) -> None:
    table, cols = _fixture(
        source,
        """
        CREATE TABLE sales (site text, currency text, unit text, amount numeric(10,2));
        INSERT INTO sales VALUES ('east','USD','kg',10),('east','USD','kg',20),
          ('east','EUR','kg',100),('east','USD','lb',200),('east','USD','lb',NULL),
          ('east','USD','lb','NaN'),('west',NULL,'kg',300),('west','GBP',' ',400);
    """,
        {"site": "location", "currency": "currency", "unit": "unit"},
    )
    row = _scan(table, cols, ["site"])
    amount = next(c for c in row["columns"] if c["name"] == "amount")
    stats = amount["statistics"]["numeric"]
    assert (
        "sum" not in stats and stats["unavailable_reason"] == "mixed_or_missing_units"
    )
    assert stats["finite_count"] == 6
    (segment,) = row["segments"]
    assert segment["population_count"] == 8 and segment["excluded_count"] == 2
    assert {d["role"] for d in segment["dimensions"]} == {
        "location",
        "currency",
        "unit",
    }
    assert {Decimal(g["numeric"]["sum"]) for g in segment["groups"]} == {30, 100, 200}
    assert sum(g["null_count"] for g in segment["groups"]) == 1
    assert sum(g["numeric"]["non_finite_count"] for g in segment["groups"]) == 1
    assert all(label not in str(segment) for label in ("USD", "EUR", "east", "kg"))


def test_all_dimensions_and_bound_groups(source: PostgresDatabase) -> None:
    table, cols = _fixture(
        source,
        """
        CREATE TABLE sales AS SELECT i AS id, i%2 AS org, i%3 AS site, i%4 AS channel,
           i%5 AS kind, i AS amount FROM generate_series(1,1200) i;
    """,
        {
            "org": "entity",
            "site": "location",
            "channel": "channel",
            "kind": "transaction_type",
            "id": "business_key",
        },
    )
    row = _scan(table, cols, ["org", "site", "channel", "kind", "id"], sampled=True)
    segments = row["segments"]
    assert len(segments) == 5
    for i, segment in enumerate(segments[:4], 2):
        assert segment["group_count"] == i
        assert (
            sum(g["population_count"] for g in segment["groups"])
            == row["row_count"]
            == 1000
        )
        assert sum(Decimal(g["numeric"]["sum"]) for g in segment["groups"]) == 500500
    excess = segments[-1]
    assert excess["group_count"] == 1000 and not excess["groups"]
    assert excess["unavailable_reason"] == "group_limit"


def test_unapproved_and_restricted_dimensions(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    table, cols = _fixture(
        source,
        "CREATE TABLE sales AS SELECT 1 amount, 'x' region, 'y' origin",
        {"origin": "source"},
    )
    record_source_assertion(
        table,
        column_id=cols["region"],
        origin="inference",
        source="guess",
        revision="1",
        properties=SourceProperties(dimension_role="location"),
    )
    with pytest.raises(ValueError, match="approved"):
        _scan(table, cols, ["region"])
    before = _scan(table, cols, ["origin"])
    monkeypatch.setattr(worker, "pii_tagged_column_ids", lambda _: {cols["origin"]})
    (withheld,) = worker.read_profiles(before["run_id"])
    assert withheld["status"] == "withheld" and not withheld["segments"]
    run = worker.submit_profile(
        [table],
        requester="test",
        segments=[
            worker.SegmentRequest(
                table_id=table,
                measure_id=cols["amount"],
                dimension_ids=[cols["origin"]],
            )
        ],
    )
    assert worker.execute_profile(run) == "failed"
    assert worker.read_profiles(run)[0]["failure_category"] == "ineligible_segment"
