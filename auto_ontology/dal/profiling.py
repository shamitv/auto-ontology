# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Durable job state for explicitly requested profiles. No source I/O here."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import func, select

from auto_ontology.catalog.segments import SegmentRequest, validate_requests
from auto_ontology.dal import session
from auto_ontology.dal.dialect import deadline, insert
from auto_ontology.dal.pii import pii_tagged_column_ids
from auto_ontology.dal.schema import (
    catalog_column,
    catalog_database,
    catalog_schema,
    catalog_table,
    column_profile,
    discovery_comparison as comparison,
    profiling_run as run,
    table_profile as profile,
)
from auto_ontology.dal.session import IN_QUERY_BATCH, store, write_transaction

# One ten-minute table plus source connection setup and publication.
_LEASE = timedelta(minutes=12)


def submit_profile(
    table_ids: list[str],
    *,
    mode: Literal["sampled", "full"] = "sampled",
    requester: str,
    segments: list[SegmentRequest] | None = None,
) -> str:
    """Queue explicit catalog IDs. Reject mixed sources before issuing any SQL there."""
    if not table_ids or len(set(table_ids)) != len(table_ids) or not requester.strip():
        raise ValueError("Expected distinct table IDs and a requester")
    if mode not in ("full", "sampled"):
        raise ValueError("Invalid profiling mode")
    with write_transaction():
        validate_requests(table_ids, segments or [])
        rows = store().query_read(
            select(catalog_schema.c.database_id)
            .select_from(catalog_table.join(catalog_schema))
            .where(catalog_table.c.id.in_(table_ids))
        )
        if len(rows) != len(table_ids) or len({r["database_id"] for r in rows}) != 1:
            raise ValueError("Expected catalog tables from one database")
        run_id = store().query_write(
            run.insert()
            .values(
                database_id=rows[0]["database_id"],
                table_ids=table_ids,
                requester=requester,
                mode=mode,
                metric_version=3,
                segment_requests=[request.model_dump() for request in segments or []],
            )
            .returning(run.c.id)
        )[0]["id"]
        store().query_write(
            profile.insert().values(
                [dict(run_id=run_id, table_id=table_id) for table_id in table_ids]
            )
        )
        return run_id


def _finish(run_id: str, status: str, reason: str | None = None) -> None:
    if reason:
        item_status = "cancelled" if status == "cancelled" else "failed"
        store().query_write(
            comparison.update()
            .where(
                comparison.c.run_id == run_id,
                comparison.c.status.in_(("queued", "running")),
            )
            .values(status=item_status, failure_category=reason)
        )
        store().query_write(
            profile.update()
            .where(
                profile.c.run_id == run_id, profile.c.status.in_(("queued", "running"))
            )
            .values(status=item_status, failure_category=reason)
        )
    store().query_write(
        run.update()
        .where(run.c.id == run_id)
        .values(
            status=status,
            finished_at=func.clock_timestamp(),
            lease_until=None,
            cancel_requested=status == "cancelled",
        )
    )


def invalidate_scope(database_name: str | None) -> None:
    """Fence queued and running local work in the reset/import transaction."""
    if not session.is_local():
        return
    if not session.in_write_transaction():
        raise RuntimeError("Scope invalidation must commit with the catalog change")
    from auto_ontology.dal.application import scope_generations as scopes

    pending = (
        select(run.c.id)
        .join(catalog_database)
        .where(run.c.status.in_(("queued", "running")))
    )
    if database_name is None:
        # The empty scope also fences writers whose sources have no jobs yet.
        store().query_write(insert(scopes).values(scope="").on_conflict_do_nothing())
        statement = scopes.update().values(generation=scopes.c.generation + 1)
    else:
        key = database_name.lower()
        statement = (
            insert(scopes)
            .values(scope=key, generation=1)
            .on_conflict_do_update(
                index_elements=[scopes.c.scope],
                set_={"generation": scopes.c.generation + 1},
            )
        )
        pending = pending.where(func.lower(catalog_database.c.name) == key)
    store().query_write(statement)
    for job in store().query_read(pending):
        _finish(job["id"], "cancelled", "scope_changed")


def _current_generation(run_id: str) -> bool:
    from auto_ontology.dal.application import scope_generations as scopes
    from auto_ontology.dal.local_schema import CATALOG

    jobs = CATALOG.tables["profiling_run"]
    databases = CATALOG.tables["catalog_database"]
    return bool(
        store().query_read(
            select(jobs.c.id)
            .select_from(
                jobs.join(databases).join(
                    scopes, scopes.c.scope == func.lower(databases.c.name)
                )
            )
            .where(jobs.c.id == run_id, jobs.c.scope_generation == scopes.c.generation)
        )
    )


def _locked(run_id: str) -> dict[str, Any]:
    rows = store().query_write(
        select(run, (run.c.lease_until <= func.clock_timestamp()).label("expired"))
        .where(run.c.id == run_id)
        .with_for_update()
    )
    if not rows:
        raise LookupError("Unknown profile run")
    row = rows[0]
    if (
        session.is_local()
        and row["status"] in ("running", "queued")
        and not _current_generation(run_id)
    ):
        row["status"] = "cancelled"
        _finish(run_id, row["status"], "scope_changed")
    elif row["status"] == "running" and row["expired"]:
        row["status"] = "cancelled" if row["cancel_requested"] else "failed"
        _finish(run_id, row["status"], "lease_expired")
    return row


def claim_run(run_id: str, *, discovery: bool = False) -> dict[str, Any] | None:
    """Serialize claims on the database row, including recovery after worker loss."""
    with write_transaction():
        databases = store().query_write(
            select(catalog_database.c.id)
            .join(run)
            .where(run.c.id == run_id)
            .with_for_update(of=catalog_database)
        )
        if not databases:
            raise LookupError("Unknown profile run")
        active = store().query_read(
            select(run.c.id).where(
                run.c.database_id == databases[0]["id"],
                run.c.status == "running",
            )
        )
        if active and _locked(active[0]["id"])["status"] == "running":
            return None
        pending = _locked(run_id)
        if bool(pending["discovery_profile_id"]) != discovery:
            raise ValueError("Wrong worker for this run")
        if pending["status"] != "queued":
            return None
        return store().query_write(
            run.update()
            .where(run.c.id == run_id, run.c.status == "queued")
            .values(
                status="running",
                started_at=func.clock_timestamp(),
                lease_until=deadline(_LEASE),
            )
            .returning(run)
        )[0]


def cancel_run(run_id: str) -> bool:
    with write_transaction():
        job = _locked(run_id)
        if job["status"] == "queued":
            _finish(run_id, "cancelled", "cancelled")
        elif job["status"] == "running":
            # Keep the exclusive claim until the worker releases its snapshot.
            store().query_write(
                run.update().where(run.c.id == run_id).values(cancel_requested=True)
            )
        else:
            return False
        return True


def can_dispatch(run_id: str) -> bool:
    with write_transaction():
        try:
            job = _locked(run_id)
        except LookupError:
            if session.is_local():
                return False  # Catalog reset cascaded through this run.
            raise
        return job["status"] == "running" and not job["cancel_requested"]


def begin_table(run_id: str, table_id: str) -> bool:
    with write_transaction():
        if not can_dispatch(run_id):
            return False
        store().query_write(
            run.update().where(run.c.id == run_id).values(lease_until=deadline(_LEASE))
        )
        return bool(
            store().query_write(
                profile.update()
                .where(
                    profile.c.run_id == run_id,
                    profile.c.table_id == table_id,
                    profile.c.status == "queued",
                )
                .values(status="running")
                .returning(profile.c.table_id)
            )
        )


def publish_table(
    run_id: str,
    table_id: str,
    *,
    columns: list[dict[str, Any]] | None = None,
    **result: Any,
) -> None:
    """The run lock fences cancellation and late results from an expired worker."""
    with write_transaction():
        if not can_dispatch(run_id):
            return
        if columns:
            # A concurrent tag insert takes a key-share lock on its column.
            # Either it commits before this check or purges our rows afterwards.
            ids = [col["column_id"] for col in columns]
            locked = store().query_write(
                select(catalog_column.c.id)
                .where(
                    catalog_column.c.table_id == table_id, catalog_column.c.id.in_(ids)
                )
                .order_by(catalog_column.c.id)
                .with_for_update()
            )
            if len(locked) != len(ids) or pii_tagged_column_ids(ids):
                columns = None
                result = dict(status="skipped", failure_category="scope_changed")
        published = store().query_write(
            profile.update()
            .where(
                profile.c.run_id == run_id,
                profile.c.table_id == table_id,
                profile.c.status == "running",
            )
            .values(**result)
            .returning(profile.c.table_id)
        )
        if published and columns:
            for start in range(0, len(columns), IN_QUERY_BATCH):
                store().query_write(
                    column_profile.insert().values(
                        [
                            dict(col, run_id=run_id, table_id=table_id)
                            for col in columns[start : start + IN_QUERY_BATCH]
                        ]
                    )
                )


def column_counts(run_id: str, table_id: str) -> list[dict[str, Any]]:
    """Read stored counts for a profile whose scope the worker has checked."""
    return store().query_read(
        select(column_profile, catalog_column.c.name)
        .select_from(column_profile.join(catalog_column))
        .where(column_profile.c.run_id == run_id, column_profile.c.table_id == table_id)
        .order_by(catalog_column.c.ordinal_position)
    )


def begin_comparison(run_id: str, comparison_id: str, statements: int) -> bool:
    with write_transaction():
        if not can_dispatch(run_id):
            return False
        store().query_write(
            run.update().where(run.c.id == run_id).values(lease_until=deadline(_LEASE))
        )
        return bool(
            store().query_write(
                comparison.update()
                .where(
                    comparison.c.id == comparison_id,
                    comparison.c.run_id == run_id,
                    comparison.c.status == "queued",
                )
                .values(status="running", statements=statements)
                .returning(comparison.c.id)
            )
        )


def finish_run(run_id: str, *, failure_category: str = "worker_error") -> None:
    """Close any unfinished items on worker failure, preserving completed ones."""
    with write_transaction():
        try:
            job = _locked(run_id)
        except LookupError:
            if session.is_local():
                return
            raise
        if job["status"] != "running":
            return
        if job["cancel_requested"]:
            _finish(run_id, "cancelled", "cancelled")
            return
        if job["discovery_profile_id"]:
            rows = store().query_read(
                select(comparison.c.status).where(comparison.c.run_id == run_id)
            )
            count = sum(r["status"] == "succeeded" for r in rows)
            total = len(rows)
        else:
            completed = store().query_read(
                select(profile.c.table_id).where(
                    profile.c.run_id == run_id, profile.c.status == "succeeded"
                )
            )
            count = len(completed)
            total = len(job["table_ids"])
        if count and count == total:
            _finish(run_id, "succeeded")
        else:
            _finish(run_id, "partial" if count else "failed", failure_category)


def run_status(run_id: str) -> str:
    with write_transaction():
        return _locked(run_id)["status"]
