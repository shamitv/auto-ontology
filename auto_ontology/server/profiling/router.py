# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Authenticated, catalog-bound PostgreSQL profiling and review operations."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from auto_ontology.catalog.segments import SegmentRequest
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling, profiling_jobs as jobs
from auto_ontology.ingestion_service.discovery import worker
from auto_ontology.ingestion_service.discovery.checks import Check
from auto_ontology.semantic.constraints import (
    integration,
    models as constraints,
    service,
)
from auto_ontology.server.identity import resolve_internal_user
from auto_ontology.server.users.postgres_dal import get_user_role
from . import read_models as models, reads


class ProfilingRoute(APIRoute):
    """Withhold raw input, driver messages and validation payloads."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def respond(request: Request) -> Response:
            try:
                response = await handle(request)
                response.headers["Cache-Control"] = "private, no-store"
                return response
            except HTTPException:
                raise
            except (reads.Conflict, constraints.Conflict):
                raise HTTPException(
                    409, "Evidence or decision changed. Refresh before reviewing."
                ) from None
            except (LookupError, profiling._Skip):
                raise HTTPException(
                    404, "Requested profiling record unavailable."
                ) from None
            except (RequestValidationError, ValueError):
                raise HTTPException(
                    422, "Check the selected inputs, coverage and profiling settings."
                ) from None
            except Exception:
                raise HTTPException(503, "Profiling service unavailable.") from None

        return respond


router = APIRouter(prefix="/profiling", route_class=ProfilingRoute)


@dataclass(frozen=True)
class Caller:
    id: str
    admin: bool


def _reader(request: Request) -> Caller:
    ident = resolve_internal_user(request, required=True)
    if not ident:
        raise HTTPException(401, "Sign in to access profiling.")
    role = get_user_role(ident)
    if role not in (s.GroupRole.ADMIN, s.GroupRole.VIEWER):
        raise HTTPException(403, "Catalog access required.")
    return Caller(ident, role == s.GroupRole.ADMIN)


Reader = Annotated[Caller, Depends(_reader)]


def _manager(caller: Reader) -> Caller:
    # Both catalog:edit and semanticCompilation:manage are admin-only.
    if not caller.admin:
        raise HTTPException(403, "Administrator access required.")
    return caller


Manager = Annotated[Caller, Depends(_manager)]
Mode = Literal["sampled", "full"]
TableIds = Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1)]


class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table_ids: TableIds
    mode: Mode = "sampled"
    segments: list[SegmentRequest] = Field(default_factory=list)


class DiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str = Field(min_length=1)
    table_ids: TableIds
    checks: list[Check] | None = Field(default=None, min_length=1)
    model_proposals: bool = False


class Accepted(BaseModel):
    run_id: str


class RunItem(BaseModel):
    id: str
    table_ids: list[str]
    status: str
    kind: str
    failure_category: str | None = None
    statements: int | None = None


class RunInfo(BaseModel):
    id: str
    database_id: str | None
    table_ids: list[str]
    kind: Literal["profile", "discovery"]
    mode: Mode
    status: str
    cancel_requested: bool
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    items: list[RunItem]
    table_names: dict[str, str]
    schema_ids: dict[str, str]


class InputColumn(models.NamedItem):
    dimension: str | None = None


class InputTable(models.NamedItem):
    database_id: str
    schema_id: str
    schema_name: str
    columns: list[InputColumn]


def _scoped_run(run_id: str, caller: Caller, *, stop: bool = False) -> RunInfo:
    info = jobs.run_info(run_id)
    tables = {}
    schemas = {}
    try:
        for tid in info["table_ids"]:
            scope = profiling._scope(info["database_id"], tid, 3)
            tables[tid] = f"{scope.schema}.{scope.table}"
            schemas[tid] = scope.schema_id
    except profiling._Skip:
        # Let the submitting administrator stop their own work after a scope
        # change. Withhold all participants, even those still in scope.
        run = s.profiling_run.c
        if not store().query_read(
            select(run.id).where(run.id == run_id, run.requester == caller.id)
        ):
            raise
        tables.clear()
        schemas.clear()
    if stop:
        info = jobs.cancel(run_id)
    if not tables:
        info.update(database_id=None, table_ids=[], items=[])
    return RunInfo.model_validate(dict(info, table_names=tables, schema_ids=schemas))


@router.get("/settings")
def settings(caller: Manager) -> jobs.ProfilingSettings:
    """Return the effective switches and maximum cost of a new run."""
    return jobs.ProfilingSettings.model_validate(jobs.settings())


@router.put("/settings")
def configure(body: jobs.ProfilingSettings, caller: Manager) -> jobs.ProfilingSettings:
    """Save profiling, compilation and model controls independently."""
    return jobs.ProfilingSettings.model_validate(
        jobs.save_settings(body.model_dump(), caller.id)
    )


@router.get("/inputs")
def inputs(
    caller: Manager, table_id: str | None = None, profile_id: str | None = None
) -> list[InputTable]:
    """List eligible fields for a scan or the successful tables of one full profile."""
    if bool(table_id) == bool(profile_id):
        raise ValueError("Choose one input")
    table, schema = s.catalog_table, s.catalog_schema
    statement = select(table.c.id, table.c.schema_id, schema.c.database_id).select_from(
        table.join(schema)
    )
    profiles = worker._profiles(profile_id) if profile_id else {}
    rows = store().query_read(
        statement.where(
            table.c.id.in_(list(profiles)) if profile_id else table.c.id == table_id
        )
    )
    result = []
    for row in rows:
        tid = row["id"]
        try:
            scope = profiling._scope(row["database_id"], tid, 3)
        except profiling._Skip:
            continue
        if profile_id and profiles[tid]["fingerprint"] != scope.fingerprint:
            continue
        result.append(
            InputTable(
                id=tid,
                name=scope.table,
                schema_id=row["schema_id"],
                schema_name=scope.schema,
                database_id=row["database_id"],
                columns=[
                    InputColumn(
                        id=cid,
                        name=name,
                        dimension=scope.dimensions[cid].role
                        if cid in scope.dimensions
                        else None,
                    )
                    for name, cid in scope.eligible.items()
                ],
            )
        )
    if not result:
        raise LookupError("No eligible tables")
    return sorted(result, key=lambda t: (t.schema_name, t.name))


@router.post("/runs", status_code=202)
def start(body: ProfileRequest, caller: Manager) -> Accepted:
    """Queue an explicit, single-source scan. Sampled mode reads at most 1,000 rows."""
    return Accepted(
        run_id=jobs.queue_profile(
            body.table_ids, mode=body.mode, segments=body.segments, requester=caller.id
        )
    )


@router.post("/discovery_runs", status_code=202)
def discover(body: DiscoveryRequest, caller: Manager) -> Accepted:
    """Queue typed checks or automatic checks against selected full-profile tables."""
    return Accepted(
        run_id=jobs.queue_discovery(
            body.profile_id,
            table_ids=body.table_ids,
            checks=body.checks,
            model_proposals=body.model_proposals,
            requester=caller.id,
        )
    )


@router.get("/runs/{run_id}")
def progress(run_id: str, caller: Manager) -> RunInfo:
    """Inspect safe per-table or per-comparison progress."""
    return _scoped_run(run_id, caller)


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: str, caller: Manager) -> RunInfo:
    """Cancel pending work and preserve already published snapshots."""
    return _scoped_run(run_id, caller, stop=True)


@router.get("/tables/{table_id}")
def table(
    table_id: str, caller: Reader, run_id: str | None = None
) -> models.TableProfile:
    """Return an authorized profile, preferring full coverage, and the latest attempt."""
    return reads.table(table_id, run_id=run_id, admin=caller.admin)


@router.get("/tables/{table_id}/history")
def history(table_id: str, caller: Reader) -> list[models.HistoryEntry]:
    """Return dated table attempts with changes between compatible snapshots."""
    return reads.history(table_id, admin=caller.admin)


@router.get("/tables/{table_id}/relationships")
def relationships(
    table_id: str, caller: Reader, run_id: str | None = None
) -> list[models.Finding]:
    """Read key and join measurements, optionally for one profile run."""
    return reads.relationships(table_id, run_id=run_id, admin=caller.admin)


@router.get("/hypotheses")
def hypotheses(
    caller: Reader,
    table_id: str | None = None,
    run_id: str | None = None,
    database_id: str | None = None,
    profile_id: str | None = None,
    scope: str | None = None,
) -> list[models.Hypothesis]:
    """List visible alternatives by source, table, discovery run, profile or kind/verdict."""
    return reads.hypotheses(
        table_id=table_id,
        run_id=run_id,
        database_id=database_id,
        profile_id=profile_id,
        scope=scope,
        admin=caller.admin,
    )


@router.get("/hypotheses/{hypothesis_id}/evidence")
def evidence(hypothesis_id: str, caller: Reader) -> models.Evidence:
    """Read the permitted controls and limitations for this hypothesis version."""
    return reads.evidence(hypothesis_id, admin=caller.admin)


@router.post("/hypotheses/{hypothesis_id}/definition_preview")
def preview(
    hypothesis_id: str, body: models.Binding, caller: Manager
) -> models.DefinitionPreview:
    """Preview a definition without reserving its question or recording a decision."""
    return reads.preview(hypothesis_id, body)


@router.post("/hypotheses/{hypothesis_id}/reviews", status_code=201)
def review(
    hypothesis_id: str, body: models.ReviewRequest, caller: Manager
) -> models.ReviewReceipt:
    """Record a decision against current evidence. Approval requires an exact preview."""
    return reads.review(hypothesis_id, body, actor=caller.id)


@router.get("/constraints")
def inspect_constraints(table_id: str, caller: Reader) -> constraints.ConstraintList:
    """Inspect reviewed constraints and evidence eligible for a new version."""
    versions, candidates = service.inspect_constraints(
        table_id,
        zone_ids=None if caller.admin else integration.viewer_zones(),
        admin=caller.admin,
    )
    return constraints.ConstraintList(
        enabled=integration.enabled(),
        constraints=versions,
        candidates=candidates if caller.admin else [],
    )


@router.post("/constraints/preview")
def preview_constraint(
    body: constraints.ConstraintDraft, caller: Manager
) -> constraints.ConstraintPreview:
    """Resolve catalog bindings and preview the exact version under review."""
    return service.preview(body)


@router.post("/constraints/reviews")
def review_constraint(
    body: constraints.ConstraintReview, caller: Manager
) -> constraints.ConstraintView:
    """Record a review decision for an unchanged constraint and its evidence."""
    return service.review(body, actor=caller.id)


@router.post("/constraints/publications")
def publish_constraint(
    body: constraints.ConstraintPublication, caller: Manager
) -> constraints.ConstraintView:
    """Stage, verify, activate or withdraw a reviewed semantic constraint."""
    return service.publish(body, actor=caller.id)
