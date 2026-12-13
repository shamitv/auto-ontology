# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""End-to-end worker tests using a disposable source and a migrated test catalog."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import os
from threading import Event
from typing import Any
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
import pytest
from sqlalchemy import func, select

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.catalog.store.provenance import (
    SourceProperties,
    record_source_assertion,
)
from auto_ontology.catalog.store.schemas import _column_ids_by_name, _table_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase, ProfileSnapshot
from auto_ontology.dal import profiling as jobs
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.infra.postgres import get_postgres_connection_string
from auto_ontology.ingestion_service import profiling as worker


@pytest.fixture
def source(monkeypatch: pytest.MonkeyPatch) -> Iterator[PostgresDatabase]:
    if not os.getenv("POSTGRES_USER"):
        pytest.skip("Requires PostgreSQL and a migrated test catalog")
    name = f"profile_{uuid4().hex[:12]}"
    admin = get_postgres_connection_string()
    url = admin.rsplit("/", 1)[0] + "/" + name
    monkeypatch.setenv("CONNECTION_STRINGS", url)
    monkeypatch.setattr(worker, "is_vault_configured", lambda: False)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            with psycopg.connect(url) as scratch:
                scratch.execute("""
                    CREATE TABLE parent (b int, a int, PRIMARY KEY (a,b));
                    CREATE TABLE child (
                        x int, y int, z int, amount numeric(12,3),
                        CONSTRAINT first_key FOREIGN KEY (x,y) REFERENCES parent (a,b),
                        CONSTRAINT second_key FOREIGN KEY (x,z) REFERENCES parent (a,b)
                    );
                    COMMENT ON COLUMN child.amount IS 'Amount in ledger currency';
                    CREATE TABLE "Quoted""Name" (id int);
                    CREATE VIEW excluded AS SELECT a FROM parent;
                    INSERT INTO parent VALUES (1,1);
                    INSERT INTO child VALUES (1,1,1,42);
                """)
            with closing(PostgresDatabase(url)) as db:
                ingest_catalog(db)
                yield db
        finally:
            conn.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )
            store().query_write(
                s.catalog_database.delete().where(s.catalog_database.c.name == name)
            )


def _ids(db: PostgresDatabase) -> dict[str, str]:
    return {
        name: ident for (_, name), ident in _table_ids_by_name(db.database_name).items()
    }


def test_independent_keys_and_conflicting_provenance(source: PostgresDatabase) -> None:
    ids = _ids(source)
    cols = _column_ids_by_name(source.database_name)
    names = {v: c for (_, _, c), v in cols.items()}
    amount = cols["public", "child", "amount"]
    for role, currency in (("business", "GBP"), ("physical_load", "USD")):
        record_source_assertion(
            ids["child"],
            column_id=amount,
            origin="approved_document",
            source="ledger",
            revision=currency,
            properties=SourceProperties(
                currency=currency, unit="major", time_zone="UTC", key_role=role
            ),
        )
    with pytest.raises(ValueError):
        record_source_assertion(
            ids["parent"],
            column_id=amount,
            origin="inference",
            source="test",
            revision="1",
            properties=SourceProperties(grain="entry"),
        )
    ingest_catalog(source)
    member = s.catalog_key_member
    rows = store().query_read(
        select(member)
        .where(member.c.table_id == ids["child"])
        .order_by(member.c.constraint_name, member.c.ordinal_position)
    )
    assert [
        (r["constraint_name"], names[r["column_id"]], names[r["target_column_id"]])
        for r in rows
    ] == [
        ("first_key", "x", "a"),
        ("first_key", "y", "b"),
        ("second_key", "x", "a"),
        ("second_key", "z", "b"),
    ]
    edge = s.column__foreign_key
    assert (
        len(store().query_read(select(edge).where(edge.c.source_column_id.in_(names))))
        == 3
    )
    assertion = s.catalog_source_assertion
    evidence = store().query_read(
        select(assertion).where(assertion.c.column_id == amount)
    )
    assert len(evidence) == 3
    assert {r["revision"] for r in evidence if r["origin"] == "approved_document"} == {
        "USD",
        "GBP",
    }
    (ddl,) = [r["properties"] for r in evidence if r["origin"] == "schema"]
    assert (
        ddl["decimal_scale"] == 3 and ddl["description"] == "Amount in ledger currency"
    )
    source.execute("ALTER TABLE child DROP CONSTRAINT first_key")
    ingest_catalog(source)
    assert {
        r["constraint_name"]
        for r in store().query_read(
            select(member).where(member.c.table_id == ids["child"])
        )
    } == {"second_key"}


def test_shared_snapshot_and_budgets(source: PostgresDatabase) -> None:
    with source.profiling_snapshot() as snapshot:
        at, count = snapshot.count_rows(
            "public", "parent", mode="full", columns=["b", "a"]
        )
        assert count == 1
        source.execute("INSERT INTO child VALUES (1,1,1,9)")
        assert snapshot.count_rows(
            "public", "child", mode="full", columns=["x", "y", "z", "amount"]
        ) == (at, 1)
    assert source.execute("SELECT count(*) FROM child").iloc[0, 0] == 2
    with (
        pytest.raises(psycopg.errors.ReadOnlySqlTransaction),
        source.profiling_snapshot() as snapshot,
    ):
        snapshot._one(sql.SQL("DELETE FROM public.child RETURNING 1"))
    with (
        pytest.raises(TimeoutError),
        source.profiling_snapshot(statements=1) as snapshot,
    ):
        snapshot.count_rows("public", "parent", mode="full", columns=["b", "a"])
    with (
        pytest.raises(TimeoutError),
        source.profiling_snapshot(timeout_s=0.1) as snapshot,
    ):
        snapshot._one(sql.SQL("SELECT pg_sleep(3)"))
    assert source.execute("SELECT count(*) FROM child").iloc[0, 0] == 2


def test_scope_and_partial_results(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(source)
    quoted = ids['Quoted"Name']
    params = conninfo_to_dict(os.environ["CONNECTION_STRINGS"])
    params.update(
        type="postgres",
        database=params.pop("dbname"),
        schemas=["public"],
        table_allow_regex=".*",
        table_deny_regex="^parent$",
    )
    monkeypatch.delenv("CONNECTION_STRINGS")
    db = s.catalog_database
    set_config = db.update().where(db.c.name == source.database_name)
    store().query_write(set_config.values(connection=params))
    run = worker.submit_profile(
        [ids["parent"], quoted, ids["excluded"]], requester="test"
    )
    assert worker.execute_profile(run) == "partial"
    rows = {r["table_id"]: r for r in worker.read_profiles(run)}
    assert rows[quoted]["row_count"] == 0
    assert rows[ids["parent"]]["failure_category"] == "excluded_table"
    assert rows[ids["excluded"]]["status"] == "skipped"
    assert rows[ids["parent"]]["row_count"] is None
    for change, reason in [
        ({"schemas": ["other"]}, "excluded_schema"),
        ({"table_deny_regex": "["}, "invalid_scope"),
    ]:
        store().query_write(set_config.values(connection={**params, **change}))
        previous = next(r for r in worker.read_profiles(run) if r["table_id"] == quoted)
        assert previous["status"] == "withheld" and previous["row_count"] is None
        blocked = worker.submit_profile([quoted], requester="test")
        assert worker.execute_profile(blocked) == "failed"
        assert worker.read_profiles(blocked)[0]["failure_category"] == reason
    store().query_write(set_config.values(connection=None))
    url = (
        get_postgres_connection_string().rsplit("/", 1)[0] + "/" + source.database_name
    )
    monkeypatch.setenv("CONNECTION_STRINGS", url + "," + url)
    blocked = worker.submit_profile([quoted], requester="test")
    assert worker.execute_profile(blocked) == "failed"
    assert (
        worker.read_profiles(blocked)[0]["failure_category"] == "ambiguous_connection"
    )


def test_pii_recheck_and_failure_isolation(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(source)
    parent, child = ids["parent"], ids["child"]
    tagged = set()
    monkeypatch.setattr(
        worker, "pii_tagged_column_ids", lambda ids: tagged.intersection(ids)
    )
    count = ProfileSnapshot.count_rows

    def change_tags(
        snapshot: ProfileSnapshot, schema: str, table: str, **kwargs: Any
    ) -> tuple[datetime, int]:
        if table == "child":
            raise TimeoutError("private source details")
        result = count(snapshot, schema, table, **kwargs)
        tagged.update(_column_ids_by_name(source.database_name).values())
        return result

    monkeypatch.setattr(ProfileSnapshot, "count_rows", change_tags)
    run = worker.submit_profile([child, parent], mode="full", requester="test")
    assert worker.execute_profile(run) == "failed"
    rows = worker.read_profiles(run)
    assert {(r["status"], r["failure_category"]) for r in rows} == {
        ("failed", "timeout"),
        ("skipped", "no_eligible_columns"),
    }
    assert all(r["row_count"] is None for r in rows)
    assert "private source details" not in str(rows)

    def unreadable(ids: list[str]) -> set[str]:
        raise RuntimeError("private tag details")

    monkeypatch.setattr(worker, "pii_tagged_column_ids", unreadable)
    run = worker.submit_profile([parent], requester="test")
    assert worker.execute_profile(run) == "failed"
    assert worker.read_profiles(run)[0]["failure_category"] == "tags_unavailable"


def test_claim_expiry_and_idempotency(source: PostgresDatabase) -> None:
    parent = _ids(source)["parent"]
    for invalid in ([], [parent, parent], [parent, "unknown"]):
        with pytest.raises(ValueError):
            worker.submit_profile(invalid, requester="test")
    first, second = [
        worker.submit_profile([parent], requester="test") for _ in range(2)
    ]
    assert jobs.claim_run(first)
    assert worker.execute_profile(second) == "queued"
    assert jobs.begin_table(first, parent)
    run = s.profiling_run
    store().query_write(
        run.update().where(run.c.id == first).values(lease_until=func.now())
    )
    assert worker.execute_profile(second) == "succeeded"
    assert worker.read_profiles(first)[0]["failure_category"] == "lease_expired"
    assert worker.execute_profile(first) == "failed"
    before = worker.read_profiles(second)
    assert worker.execute_profile(second) == "succeeded"
    assert worker.read_profiles(second) == before


def test_no_overlap_during_remote_cancellation(source: PostgresDatabase) -> None:
    table_id = _ids(source)["parent"]
    first, second = [
        worker.submit_profile([table_id], requester="test") for _ in range(2)
    ]
    assert jobs.claim_run(first)
    assert jobs.begin_table(first, table_id)
    assert worker.cancel_profile(first)
    assert worker.execute_profile(second) == "queued"
    jobs.publish_table(first, table_id, status="failed", failure_category="timeout")
    jobs.finish_run(first)
    assert worker.read_profiles(first)[0]["status"] == "cancelled"
    assert worker.execute_profile(second) == "succeeded"


def test_schema_change_cannot_replace_prior_count(source: PostgresDatabase) -> None:
    table_id = _ids(source)["parent"]
    first = worker.submit_profile([table_id], requester="test")
    assert worker.execute_profile(first) == "succeeded"
    source.execute("ALTER TABLE parent ADD COLUMN new_field text")
    second = worker.submit_profile([table_id], requester="test")
    assert worker.execute_profile(second) == "failed"
    assert worker.read_profiles(second)[0]["row_count"] is None
    assert worker.read_profiles(first)[0]["row_count"] == 1


def test_cancellation_preserves_completed_tables(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _ids(source)
    selected = [ids["parent"], ids["child"], ids['Quoted"Name']]
    queued = worker.submit_profile(selected, requester="test")
    assert worker.cancel_profile(queued)
    assert worker.execute_profile(queued) == "cancelled"
    run = worker.submit_profile(selected, requester="test")
    started = Event()
    count = ProfileSnapshot.count_rows

    def wait_on_child(
        snapshot: ProfileSnapshot, schema: str, table: str, **kwargs: Any
    ) -> tuple[datetime, int]:
        if table == "child":
            started.set()
            snapshot._one(sql.SQL("SELECT pg_sleep(8)"))
        return count(snapshot, schema, table, **kwargs)

    monkeypatch.setattr(ProfileSnapshot, "count_rows", wait_on_child)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(worker.execute_profile, run)
        assert started.wait(timeout=5)
        assert worker.cancel_profile(run)
        assert task.result(timeout=4) == "cancelled"
    rows = {r["table_id"]: r for r in worker.read_profiles(run)}
    assert rows[selected[0]]["row_count"] == 1
    assert all(
        rows[tid]["status"] == "cancelled" and rows[tid]["row_count"] is None
        for tid in selected[1:]
    )
