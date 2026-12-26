# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Claims and publication use the same write boundary as imports and resets."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from multiprocessing import get_context
from pathlib import Path
from threading import Barrier

from sqlalchemy import Engine

from auto_ontology.dal import profiling as jobs, reset, schema, session
from auto_ontology.dal.scope_lock import hold_scope, share_scope


def _submit(name: str) -> str:
    write = session.store().query_write
    write(schema.catalog_database.insert().values(id=name, name=name))
    write(schema.catalog_schema.insert().values(id=name, name="main", database_id=name))
    write(schema.catalog_table.insert().values(id=name, name="items", schema_id=name))
    return jobs.submit_profile([name], requester="owner")


def _publish(job: str, name: str) -> None:
    jobs.publish_table(
        job,
        name,
        status="succeeded",
        snapshot_at=datetime.now(UTC),
        fingerprint="abc",
        row_count=42,
    )
    jobs.finish_run(job)


def test_exclusive_lease_and_recovery(local: Engine) -> None:
    first = _submit("Books")
    second = jobs.submit_profile(["Books"], requester="owner")
    ready = Barrier(2)

    def claim():
        ready.wait(timeout=5)
        return jobs.claim_run(first)

    with ThreadPoolExecutor(max_workers=2) as pool:
        contenders = [pool.submit(claim) for _ in range(2)]
        assert sum(c.result() is not None for c in contenders) == 1

    assert jobs.begin_table(first, "Books")
    assert jobs.claim_run(second) is None
    run = schema.profiling_run
    session.store().query_write(
        run.update()
        .where(run.c.id == first)
        .values(lease_until=datetime.now(UTC) - timedelta(minutes=5))
    )
    assert jobs.claim_run(second)
    _publish(first, "Books")
    assert jobs.run_status(first) == "failed"
    assert jobs.begin_table(second, "Books")
    _publish(second, "Books")
    assert jobs.run_status(second) == "succeeded"
    assert session.store().query_read(
        "SELECT row_count, failure_category FROM table_profile ORDER BY row_count"
    ) == [
        {"row_count": None, "failure_category": "lease_expired"},
        {"row_count": 42, "failure_category": None},
    ]


def test_reset_fences_only_affected_workers(local: Engine) -> None:
    first = _submit("Books")
    second = _submit("Movies")
    assert jobs.claim_run(first) and jobs.begin_table(first, "Books")
    reset.delete_semantic_layer("Books")
    _publish(first, "Books")
    assert jobs.run_status(first) == "cancelled"
    assert jobs.claim_run(second)
    pending = jobs.submit_profile(["Books"], requester="owner")
    assert jobs.claim_run(pending)
    reset.delete_all_data("Books")
    _publish(pending, "Books")
    assert jobs.can_dispatch(second)
    assert session.store().query_read("SELECT name FROM catalog_database") == [
        {"name": "Movies"}
    ]
    fresh = _submit("Books")
    assert jobs.claim_run(fresh)
    assert session.store().query_read(
        "SELECT scope_generation FROM profiling_run WHERE database_id = 'Books'"
    ) == [{"scope_generation": 2}]
    reset.delete_all_data()
    assert not jobs.can_dispatch(second) and not jobs.can_dispatch(fresh)
    assert not session.store().query_read("PRAGMA foreign_key_check")


def test_stale_generation_blocks_publish_after_restart(tmp_path: Path) -> None:
    from py_ontology._storage import open_storage

    with open_storage(tmp_path):
        job = _submit("Books")
        assert jobs.claim_run(job) and jobs.begin_table(job, "Books")
    with open_storage(tmp_path):
        # Even without the normal cancellation notification, the final writer
        # must compare its durable snapshot with the current generation.
        session.store().query_write("UPDATE app_scope_generation SET generation=1")
        _publish(job, "Books")
        assert jobs.run_status(job) == "cancelled"
        assert session.store().query_read(
            "SELECT failure_category,row_count FROM table_profile"
        ) == [{"failure_category": "scope_changed", "row_count": None}]


def _reset_in_child(path, ready, entered):
    with session.local_store(path):
        # A writer in the same scope and a reset in another may coexist.
        with share_scope("books"), hold_scope("Movies"):
            ready.set()
        with hold_scope("books"):
            entered.set()


def test_scope_lock_across_processes(local: Engine) -> None:
    ctx = get_context("spawn")
    ready, entered = ctx.Event(), ctx.Event()
    child = ctx.Process(
        target=_reset_in_child, args=(Path(local.url.database), ready, entered)
    )
    with share_scope("Books"):
        child.start()
        assert ready.wait(20)
        assert not entered.wait(0.2)
        # No SQLite writer is held across an upload's external work.
        assert _submit("Movies")
    child.join(20)
    assert entered.is_set() and child.exitcode == 0
