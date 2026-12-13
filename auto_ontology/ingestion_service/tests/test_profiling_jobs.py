# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Run dispatch, budget, and cancellation checks on a real PostgreSQL source."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any

from psycopg import sql
import pytest
from sqlalchemy import func

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.catalog.store.schemas import _table_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase, ProfileSnapshot
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.ingestion_service import profiling, profiling_jobs as queue
from auto_ontology.ingestion_service.discovery.checks import Quality
from auto_ontology.ingestion_service.profile_summary import read_profile_summary


@pytest.fixture
def tables(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> Iterator[dict[str, str]]:
    monkeypatch.setattr(queue, "is_admin", lambda user: user == "operator")
    monkeypatch.delenv("ENABLE_PROFILE_SUMMARIES", raising=False)
    config = s.profiling_settings
    previous = store().query_write(config.delete().returning(config))
    try:
        yield {
            name: tid
            for (_, name), tid in _table_ids_by_name(source.database_name).items()
        }
    finally:
        with write_transaction():
            store().query_write(config.delete())
            if previous:
                store().query_write(config.insert().values(previous))


def _set(**overrides: Any) -> None:
    requested = queue.settings() | overrides
    assert queue.save_settings(requested, "operator") == requested
    assert queue.settings() == requested


def _queue(*ids: str, mode: str = "sampled") -> str:
    return queue.queue_profile(list(ids), mode=mode, requester="operator", segments=[])


def _execute(run_id: str) -> dict[str, Any]:
    job = queue._next_job()
    assert job and job["id"] == run_id
    queue._execute(job)
    return queue.run_info(run_id)


def test_switches_and_summary_override(
    tables: dict[str, str], source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert queue.settings() == dict(
        profiling_enabled=False,
        summaries_enabled=False,
        model_proposals_enabled=False,
        statement_timeout_s=120,
        item_timeout_s=600,
        statement_budget=100,
    )
    with pytest.raises(ValueError, match="Profiling disabled"):
        _queue(tables["parent"])
    monkeypatch.setenv("ENABLE_PROFILE_SUMMARIES", "true")
    assert queue.settings()["summaries_enabled"]
    for invalid in (
        {"item_timeout_s": 601},
        {"statement_timeout_s": 121},
        {"statement_budget": 0},
        {"statement_budget": True},
        {"seen": False},
    ):
        with pytest.raises(ValueError):
            queue.save_settings(queue.settings() | invalid, "operator")
    _set(profiling_enabled=True, summaries_enabled=False)
    with pytest.raises(ValueError, match="unavailable"):
        _queue(tables["parent"], tables["excluded"])
    assert queue._next_job() is None
    source.execute("INSERT INTO parent SELECT i,i FROM generate_series(2,12) i")
    tid = tables["parent"]
    info = _execute(_queue(tid, mode="full"))
    assert info["status"] == "succeeded"
    assert read_profile_summary(tid) is None
    _set(profiling_enabled=False, summaries_enabled=True)
    assert read_profile_summary(tid).run_id == info["id"]
    assert queue._next_job() is None


def test_discovery_is_scoped_and_reserves_the_entire_comparison(
    tables: dict[str, str],
) -> None:
    parent, child = tables["parent"], tables["child"]
    _set(profiling_enabled=True, statement_budget=2)
    pid = _queue(parent, child, mode="full")
    assert _execute(pid)["status"] == "succeeded"
    for checks, proposals in (([Quality(table=child)], False), (None, True)):
        with pytest.raises(ValueError):
            queue.queue_discovery(
                pid,
                table_ids=[parent],
                checks=checks,
                model_proposals=proposals,
                requester="operator",
            )
    rid = queue.queue_discovery(
        pid,
        table_ids=[parent],
        checks=None,
        model_proposals=False,
        requester="operator",
    )
    _set(statement_budget=100)
    info = _execute(rid)
    assert info["table_ids"] == [parent] and info["kind"] == "discovery"
    assert info["status"] == "partial"
    quality, key = info["items"]
    assert quality["status"] == "succeeded" and quality["kind"] == "quality"
    assert key["status"] == "skipped" and key["failure_category"] == "statement_budget"
    assert not key["statements"] and "request" not in key
    _set(model_proposals_enabled=True)
    rid = queue.queue_discovery(
        pid,
        table_ids=[child],
        checks=None,
        model_proposals=True,
        requester="operator",
    )
    _set(model_proposals_enabled=False)
    assert _execute(rid)["items"][0]["failure_category"] == "proposals_disabled"


def test_revoked_actor_and_disabled_queue(
    tables: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(profiling_enabled=True)
    first, second = _queue(tables["parent"]), _queue(tables["child"])
    with monkeypatch.context() as m:
        m.setattr(queue, "is_admin", lambda _: False)
        assert _execute(first)["items"][0]["failure_category"] == "access_revoked"
    _set(profiling_enabled=False)
    assert _execute(second)["items"][0]["failure_category"] == "profiling_disabled"


def test_queued_scan_cannot_be_redirected_to_a_changed_schema(
    tables: dict[str, str], source: PostgresDatabase
) -> None:
    _set(profiling_enabled=True)
    rid = _queue(tables["parent"])
    source.execute("ALTER TABLE parent ADD COLUMN extra int")
    ingest_catalog(source)
    info = _execute(rid)
    assert info["items"][0]["failure_category"] == "scope_changed"
    assert profiling.read_profiles(rid)[0]["row_count"] is None


def test_worker_failure_closes_unfinished_items(
    tables: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _set(profiling_enabled=True)
    rid = _queue(tables["parent"], tables["child"])
    begin = queue.jobs.begin_table

    def interrupted(run_id: str, table_id: str) -> bool:
        if table_id == tables["child"]:
            raise RuntimeError("private-canary")
        return begin(run_id, table_id)

    monkeypatch.setattr(queue.jobs, "begin_table", interrupted)
    info = _execute(rid)
    assert info["status"] == "partial"
    done, failed = info["items"]
    assert done["status"] == "succeeded"
    assert failed["status"] == "failed" and failed["failure_category"] == "worker_error"
    assert "private-canary" not in caplog.text + str(info)


def test_one_claim_and_expired_worker_recovery(tables: dict[str, str]) -> None:
    tid = tables["parent"]
    internal = profiling.submit_profile([tid], requester="manual")
    _set(profiling_enabled=True)
    rid = _queue(tid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(queue._next_job) for _ in range(2)]
        assert [job["id"] for f in attempts if (job := f.result())] == [rid]
    assert queue.run_info(internal)["status"] == "queued"
    run = s.profiling_run
    store().query_write(
        run.update().where(run.c.id == rid).values(lease_until=func.now())
    )
    queue._reconcile(set())
    assert queue.run_info(rid)["items"][0]["failure_category"] == "lease_expired"
    assert queue._next_job() is None
    assert profiling.execute_profile(internal) == "succeeded"
    second = _queue(tid)
    assert queue.cancel(second)["status"] == "cancelled"
    assert queue.cancel(second)["status"] == "cancelled"
    assert queue._next_job() is None


def test_gateway_cancellation_interrupts_the_owning_dispatcher(
    tables: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    started = Event()
    measure = ProfileSnapshot.measure_table

    def pause(
        snapshot: ProfileSnapshot, schema: str, table: str, **kwargs: Any
    ) -> dict:
        if table == "child":
            started.set()
            snapshot._one(sql.SQL("SELECT pg_sleep(10)"))
        return measure(snapshot, schema, table, **kwargs)

    monkeypatch.setattr(ProfileSnapshot, "measure_table", pause)
    _set(profiling_enabled=True)
    parent, child = tables["parent"], tables["child"]
    rid = _queue(parent, child)
    next_run = _queue(parent)

    async def check() -> None:
        dispatcher = queue.ProfilingDispatcher()
        dispatcher.start()
        try:
            assert await asyncio.to_thread(started.wait, 5)
            assert queue.run_info(next_run)["status"] == "queued"
            assert queue.cancel(rid)["cancel_requested"]
            for _ in range(60):
                if queue.run_info(next_run)["status"] == "succeeded":
                    break
                await asyncio.sleep(0.1)
            assert queue.run_info(next_run)["status"] == "succeeded"
        finally:
            await dispatcher.stop()

    asyncio.run(check())
    info = queue.run_info(rid)
    assert info["status"] == "cancelled"
    assert [i["status"] for i in info["items"]] == ["succeeded", "cancelled"]
    assert info["finished_at"] >= info["started_at"] >= info["requested_at"]


@pytest.mark.parametrize("limit", ["statement_timeout_s", "item_timeout_s"])
def test_time_limits_are_saved_at_submission(
    tables: dict[str, str], monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    def delay(snapshot: ProfileSnapshot, *args: Any, **kwargs: Any) -> dict:
        snapshot._one(sql.SQL("SELECT pg_sleep(3)"))
        raise AssertionError("Missed timeout")

    monkeypatch.setattr(ProfileSnapshot, "measure_table", delay)
    _set(profiling_enabled=True, **{limit: 1})
    rid = _queue(tables["parent"], mode="full")
    _set(statement_timeout_s=120, item_timeout_s=600)
    info = _execute(rid)
    assert info["mode"] == "full" and info["status"] == "failed"
    assert info["items"][0]["failure_category"] == "timeout"
