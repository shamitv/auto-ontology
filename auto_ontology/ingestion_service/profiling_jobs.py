# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Queue gateway requests in the catalog. Only the ingestion service runs them."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from auto_ontology.dal.dialect import insert, json_text

from auto_ontology.catalog.segments import SegmentRequest, validate_bindings
from auto_ontology.dal import profiling as jobs, schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.server.users.postgres_dal import is_admin
from . import profiling
from .discovery import worker as discovery
from .discovery.checks import Check

logger = logging.getLogger(__name__)
Row = dict[str, Any]
run = s.profiling_run
config = s.profiling_settings


class ProfilingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profiling_enabled: bool
    summaries_enabled: bool
    model_proposals_enabled: bool
    statement_timeout_s: int = Field(ge=1, le=120)
    item_timeout_s: int = Field(ge=1, le=600)
    statement_budget: int = Field(ge=1, le=100)


def settings() -> Row:
    """Preserve Phase 5's deployment option until an administrator saves settings."""
    rows = store().query_read(
        select(*(config.c[k] for k in ProfilingSettings.model_fields)).where(
            config.c.id == "global"
        )
    )
    if rows:
        return rows[0]
    return dict(
        profiling_enabled=False,
        summaries_enabled=os.getenv("ENABLE_PROFILE_SUMMARIES", "").strip().lower()
        == "true",
        model_proposals_enabled=False,
        statement_timeout_s=120,
        item_timeout_s=600,
        statement_budget=100,
    )


def save_settings(values: Row, actor: str) -> Row:
    if not actor.strip():
        raise ValueError("Operator required")
    checked = ProfilingSettings.model_validate(values).model_dump()
    fields = dict(checked, updated_by=actor, updated_at=func.clock_timestamp())
    store().query_write(
        insert(config)
        .values(id="global", **fields)
        .on_conflict_do_update(index_elements=[config.c.id], set_=fields)
    )
    return checked


def _budgets(model_proposals: bool) -> Row:
    values = settings()
    if not values["profiling_enabled"]:
        raise ValueError("Profiling disabled")
    if model_proposals and not values["model_proposals_enabled"]:
        raise ValueError("Model proposals disabled")
    return {
        key: values[key]
        for key in ("item_timeout_s", "statement_timeout_s", "statement_budget")
    }


def _bind(run_id: str, options: Row) -> None:
    """Make a queued job dispatchable in the same transaction as submission."""
    store().query_write(
        run.update().where(run.c.id == run_id).values(execution_options=options)
    )


def queue_profile(
    table_ids: list[str], *, mode: str, segments: list[SegmentRequest], requester: str
) -> str:
    with write_transaction():
        options = _budgets(False)
        run_id = jobs.submit_profile(
            table_ids, mode=mode, segments=segments, requester=requester
        )
        database_id = store().query_read(
            select(run.c.database_id).where(run.c.id == run_id)
        )[0]["database_id"]
        # Discovery is already bound to its originating full profile. For a
        # fresh scan, bind the precise source, schema and PII policy selected
        # by the operator so a queued run cannot be redirected after submit.
        fingerprints = {}
        for table_id in table_ids:
            try:
                scope = profiling._scope(database_id, table_id, 3)
            except profiling._Skip:
                raise ValueError("Table unavailable for profiling") from None
            fingerprints[table_id] = scope.fingerprint
            for request in segments:
                if request.table_id == table_id:
                    validate_bindings(
                        request, set(scope.eligible.values()), scope.dimensions
                    )
        _bind(run_id, dict(options, fingerprints=fingerprints))
        return run_id


def queue_discovery(
    profile_id: str,
    *,
    table_ids: list[str],
    checks: list[Check] | None,
    model_proposals: bool,
    requester: str,
) -> str:
    with write_transaction():
        options = _budgets(model_proposals)
        try:
            run_id = discovery.submit_discovery(
                profile_id,
                table_ids=table_ids,
                checks=checks,
                model_proposals=model_proposals,
                requester=requester,
            )
        except profiling._Skip:
            raise ValueError("Profile unavailable for discovery") from None
        _bind(run_id, options)
        return run_id


def run_info(run_id: str) -> Row:
    """Read one consistent progress snapshot without requests or source values."""
    with write_transaction():
        jobs.run_status(run_id)  # Lock the row and fence any expired attempt.
        info = store().query_read(
            select(
                run.c.id,
                run.c.database_id,
                run.c.table_ids,
                run.c.mode,
                run.c.status,
                run.c.cancel_requested,
                run.c.requested_at,
                run.c.started_at,
                run.c.finished_at,
                run.c.discovery_profile_id,
            ).where(run.c.id == run_id)
        )[0]
        if info.pop("discovery_profile_id"):
            item = s.discovery_comparison.c
            info["kind"] = "discovery"
            info["items"] = store().query_read(
                select(
                    item.id,
                    item.table_ids,
                    item.status,
                    item.failure_category,
                    json_text(item.request, "kind").label("kind"),
                    item.statements,
                )
                .where(item.run_id == run_id)
                .order_by(item.position)
            )
        else:
            table = s.table_profile.c
            info["kind"] = "profile"
            rows = store().query_read(
                select(table.table_id, table.status, table.failure_category).where(
                    table.run_id == run_id
                )
            )
            by_table = {r["table_id"]: r for r in rows}
            info["items"] = [
                dict(
                    id=tid,
                    table_ids=[tid],
                    kind="table",
                    statements=None,
                    status=by_table[tid]["status"] if tid in by_table else "skipped",
                    failure_category=by_table[tid]["failure_category"]
                    if tid in by_table
                    else "table_removed",
                )
                for tid in info["table_ids"]
            ]
        return info


def cancel(run_id: str) -> Row:
    """The owning ingestion process observes this write and interrupts its snapshot."""
    with write_transaction():
        jobs.cancel_run(run_id)
        return run_info(run_id)


def _next_job() -> Row | None:
    """Skip busy databases. claim_run serializes competing replicas on the source."""
    active = run.alias("active")
    pending = store().query_read(
        select(run.c.id, run.c.discovery_profile_id)
        .where(
            run.c.status == "queued",
            run.c.execution_options.is_not(None),
            ~select(active.c.id)
            .where(
                active.c.database_id == run.c.database_id,
                active.c.status == "running",
                active.c.lease_until > func.clock_timestamp(),
            )
            .exists(),
        )
        .order_by(run.c.requested_at, run.c.id)
        .limit(1)
    )
    if not pending:
        return None
    row = pending[0]
    return jobs.claim_run(row["id"], discovery=bool(row["discovery_profile_id"]))


def _execute(job: Row) -> None:
    """Recheck the caller and operator switches after claiming a queued request."""
    run_id = job["id"]
    try:
        if not jobs.can_dispatch(run_id):
            jobs.finish_run(run_id)
            return
        if not is_admin(job["requester"]):
            jobs.finish_run(run_id, failure_category="access_revoked")
            return
        values = settings()
        if not values["profiling_enabled"]:
            jobs.finish_run(run_id, failure_category="profiling_disabled")
            return
        if job["model_proposals"] and not values["model_proposals_enabled"]:
            jobs.finish_run(run_id, failure_category="proposals_disabled")
            return
        if job["discovery_profile_id"]:
            discovery._run_discovery(job)
        else:
            profiling._run_profile(job)
    except Exception:
        # The exception may contain credentials or source values.
        logger.warning("Profiling worker failed for run %s", run_id)
        jobs.finish_run(run_id)


def _reconcile(owned: set[str]) -> None:
    """Recover abandoned runs even when there is no new work for the source."""
    expired = store().query_read(
        select(run.c.id).where(
            run.c.status == "running",
            run.c.execution_options.is_not(None),
            run.c.lease_until <= func.clock_timestamp(),
        )
    )
    for row in expired:
        try:
            jobs.run_status(row["id"])
        except LookupError:
            pass  # The catalog database was removed.
    if owned:
        running = store().query_read(
            select(run.c.id).where(
                run.c.id.in_(owned), run.c.status == "running", ~run.c.cancel_requested
            )
        )
        for run_id in owned - {row["id"] for row in running}:
            profiling._interrupt(run_id)


class ProfilingDispatcher:
    """Bounded consumers of explicit requests. Polling never creates a scan."""

    def __init__(self) -> None:
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._poll())

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task

    async def _poll(self) -> None:
        owned: dict[str, asyncio.Task[None]] = {}
        while not self._stop.is_set():
            try:
                for run_id in list(owned):
                    if owned[run_id].done():
                        owned.pop(run_id).result()
                await asyncio.to_thread(_reconcile, set(owned))
                while len(owned) < 2 and not self._stop.is_set():
                    job = await asyncio.to_thread(_next_job)
                    if not job:
                        break
                    owned[job["id"]] = asyncio.create_task(
                        asyncio.to_thread(_execute, job)
                    )
            except Exception:
                logger.warning("Profiling queue temporarily unavailable")
            try:
                await asyncio.wait_for(self._stop.wait(), 1)
            except TimeoutError:
                pass
        for run_id in owned:
            try:
                await asyncio.to_thread(profiling.cancel_profile, run_id)
            except Exception:
                logger.warning(
                    "Could not cancel profiling run %s during shutdown", run_id
                )
        await asyncio.gather(*owned.values(), return_exceptions=True)
