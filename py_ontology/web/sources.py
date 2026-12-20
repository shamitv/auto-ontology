# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Web operations that must never dispatch to the separate deployment's services."""

import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request

from auto_ontology.dal import application, connections, reset, terms
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.ingestion_service import history
from py_ontology import _sources, _secrets
from py_ontology.web.models import effective
from auto_ontology.vdb import reindex
from sqlalchemy import select
from auto_ontology.server.connections.router import ConnectionBody, ConnectionTestBody
from auto_ontology.server.responses import (
    ConnectionListResponse,
    ConnectionResponse,
    ConnectionTestResponse,
    EnvConnectionListResponse,
    SemanticStatusResponse,
    StatusResponse,
)
from py_ontology.web.settings import save
from py_ontology.documentation import policy
from auto_ontology.semantic import local_relationships
from py_ontology._jobs import changing, PREFIX

router = APIRouter()


def _present(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "database_name": row["database"],
        "connection": {k: v for k, v in row.items() if k not in _sources.PRIVATE},
    }


@router.get("/connections/source")
def external(request: Request) -> bool:
    return (
        bool(request.app.state.source_labels)
        or "sources" in request.app.state.settings.managed
    )


@router.get("/connections/env", response_model=EnvConnectionListResponse)
def external_list(request: Request) -> dict[str, Any]:
    rows = request.app.state.source_labels
    return {"data": rows, "count": len(rows)}


def labels(sources: tuple[str, ...]) -> list[str]:
    # Never keep source credentials in the web application's state.
    return [f"{urlsplit(src).scheme}://***" for src in sources]


@router.get("/connections", response_model=ConnectionListResponse)
def listing(request: Request) -> dict[str, Any]:
    rows = []
    if not external(request):
        for row in connections.list_connections():
            if request.state.account["role"] == "admin":
                row = _secrets.read("source:" + row["database"])[1] or row
            rows.append(_present(row))
    return {"data": rows, "count": len(rows)}


def _check(request: Request, data: dict[str, Any], name: str | None):
    if external(request):
        raise HTTPException(409, "Sources are managed at startup")
    database = data.get("database")
    if (
        not isinstance(database, str)
        or not database.strip()
        or database != database.strip()
        or database in {".", ".."}
        or any(c in database for c in "/\\?#")
    ):
        raise HTTPException(422, "A database name is required")
    if name is not None and database != name:
        raise HTTPException(422, "Cannot change a connection's identity")
    current = next(
        (
            r
            for r in connections.list_connections()
            if r["database"].casefold() == database.casefold()
        ),
        None,
    )
    if current and current["database"] != database:
        raise HTTPException(409, "A connection already uses this name")
    if current and name is None:
        raise HTTPException(409, "Connection already exists")
    if not current and name is not None:
        raise HTTPException(404, "Unknown connection")
    revision, stored = _secrets.read("source:" + database)
    try:
        row = _sources.candidate(data, stored)
        if current and current["type"] not in (
            row["type"],
            "postgres" if row["type"] == "postgresql" else row["type"],
        ):
            raise ValueError()
        schemas = _sources.test_source(row)
    except ImportError:
        raise HTTPException(
            422, "Source driver unavailable. Check the driver installation."
        ) from None
    except Exception:
        raise HTTPException(
            422, "Connection test failed. Check the path, settings, scope and driver."
        ) from None
    return revision, row, schemas


@router.post("/connections/test", response_model=ConnectionTestResponse)
def test(request: Request, body: ConnectionTestBody) -> dict[str, Any]:
    _, _, schemas = _check(request, body.connection, body.replacing)
    return {"success": True, "schemas": schemas}


class NewConnection(ConnectionBody):
    documentation_examples: bool = False


def _put(
    request: Request, body: ConnectionBody, name: str | None = None
) -> dict[str, Any]:
    revision, row, _ = _check(request, body.connection, name)
    database = row["database"]
    if name is not None and _secrets.read("source:" + name) == (revision, row):
        # A repeated Save must not invalidate a running draft or reingest.
        return {"data": _present(row)}
    with changing(request), write_transaction():
        _secrets.save("source:" + database, row, revision)
        if name is None and row["type"] == "sqlite":
            local_relationships.register_new_source(database)
            save(
                policy.PENDING + database,
                json.dumps(
                    isinstance(body, NewConnection) and body.documentation_examples
                ),
            )
        connections.insert_connection(
            database_name=database,
            connection=json.dumps({"database": database, "type": row["type"]}),
        )
        save("pending_ingest:" + database, datetime.now(UTC).isoformat())
    return {"data": _present(row)}


@router.post("/connections", response_model=ConnectionResponse, status_code=201)
def create(request: Request, body: NewConnection) -> dict[str, Any]:
    return _put(request, body)


@router.put("/connections/{database_name}", response_model=ConnectionResponse)
def update(
    database_name: str, request: Request, body: ConnectionBody
) -> dict[str, Any]:
    return _put(request, body, database_name)


@router.delete("/connections/{database_name}", response_model=ConnectionResponse)
def remove(database_name: str, request: Request) -> dict[str, Any]:
    if external(request):
        raise HTTPException(409, "Sources are managed at startup")
    if not any(
        row["database"] == database_name for row in connections.list_connections()
    ):
        raise HTTPException(404, "Unknown connection")
    with changing(request), write_transaction():
        _secrets.remove("source:" + database_name)
        reset.delete_all_data(database_name)
        local_relationships.unregister(database_name)
        config = application.configurations
        store().query_write(
            config.delete().where(
                config.c.key.in_(
                    [
                        "pending_ingest:" + database_name,
                        PREFIX + database_name,
                        policy.KEY + database_name,
                        policy.PENDING + database_name,
                    ]
                )
            )
        )
    return {"data": {"database_name": database_name}}


class SetupStatus(SemanticStatusResponse):
    queryable: bool
    missing: list[str]
    sources: dict[str, str]
    compilation: str
    worker_available: bool


@router.get("/semantic-compilation/status", response_model=SetupStatus)
def status(request: Request) -> dict[str, Any]:
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator:
        return {
            **coordinator.status(),
            "last_success_at": history.get_last_successful_run(),
            "last_failure_at": history.get_last_failure_if_most_recent(),
        }
    settings = request.app.state.settings
    missing = []
    try:
        saved = _secrets.read("models")[1]
        missing = [
            role
            for role in ("reasoning", "embedding")
            if not effective(settings, saved, role)
        ]
    except _secrets.LockedSettings:
        missing.append("settings key")
    names = (
        [r["database"] for r in connections.list_connections()]
        if not external(request)
        else [f"Source {i + 1}" for i, _ in enumerate(settings.sources)]
    )
    if not names:
        missing.append("source")
    pending = {
        row["key"]
        for row in store().query_read(select(application.configurations.c.key))
    }
    states = {
        name: "pending ingestion"
        if "pending_ingest:" + name in pending
        else "configured"
        for name in names
    }
    for entry in reindex.status():
        if entry.database in states and entry.state != "ready":
            states[entry.database] = "reindex required"
    calculated = terms.semantic_layer_calculated()
    worker = getattr(request.app.state, "chat_pool", None) is not None
    return {
        "queryable": worker and calculated,
        "worker_available": worker,
        "compilation": "pending"
        if "pending_semantic_compile" in pending
        else "compiled"
        if calculated
        else "not compiled",
        "sources": states,
        "missing": missing,
        "calculated": calculated,
        "running": False,
        "last_success_at": history.get_last_successful_run(),
        "last_failure_at": history.get_last_failure_if_most_recent(),
    }


@router.post(
    "/semantic-compilation/reset", response_model=StatusResponse, status_code=202
)
def semantic_reset(
    request: Request, database_name: str | None = None
) -> dict[str, str]:
    if database_name is not None and not database_name.strip():
        raise HTTPException(422, "Invalid database")
    with changing(request):
        reset.delete_semantic_layer(database_name)
        save("pending_semantic_compile", datetime.now(UTC).isoformat())
    return {"status": "accepted"}


def _enqueue(
    request: Request, database_name: str | None, *, rebuild: bool
) -> dict[str, str]:
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is None:
        raise HTTPException(503, "Worker unavailable")
    coordinator.enqueue(database_name, rebuild=rebuild)
    return {"status": "accepted"}


@router.post(
    "/semantic-compilation/reindex", response_model=StatusResponse, status_code=202
)
def reindex_source(
    request: Request, database_name: str | None = None
) -> dict[str, str]:
    """Rebuild compatible indexes for one configured source or all idle sources."""
    return _enqueue(request, database_name, rebuild=True)


@router.post(
    "/semantic-compilation/retry", response_model=StatusResponse, status_code=202
)
def retry_source(request: Request, database_name: str) -> dict[str, str]:
    """Retry a failed stage or refresh a completed source."""
    return _enqueue(request, database_name, rebuild=False)
