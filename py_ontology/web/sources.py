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
from auto_ontology.server.connections import service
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

router = APIRouter()
_FIELDS = {"type", "database", "host", "port", "user", "schema"}


def _present(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "database_name": row["database"],
        "connection": {k: v for k, v in row.items() if k in _FIELDS},
    }


@router.get("/connections/source")
def external(request: Request) -> bool:
    return bool(request.app.state.source_labels)


@router.get("/connections/env", response_model=EnvConnectionListResponse)
def external_list(request: Request) -> dict[str, Any]:
    rows = request.app.state.source_labels
    return {"data": rows, "count": len(rows)}


def labels(sources: tuple[str, ...]) -> list[str]:
    # Never keep source credentials in the web application's state.
    return [f"{urlsplit(src).scheme}://***" for src in sources]


@router.get("/connections", response_model=ConnectionListResponse)
def listing() -> dict[str, Any]:
    rows = [_present(row) for row in connections.list_connections()]
    return {"data": rows, "count": len(rows)}


@router.post("/connections/test", response_model=ConnectionTestResponse)
def test(body: ConnectionTestBody) -> dict[str, Any]:
    if any("sso" in k.lower() or k == "access_token_override" for k in body.connection):
        raise HTTPException(422, "Delegated authentication is unavailable")
    try:
        schemas = service.test_connection(
            connection=body.connection, replacing=body.replacing
        )
    except LookupError:
        raise HTTPException(404, "Unknown connection") from None
    except Exception:
        raise HTTPException(
            422, "Connection test failed. Check the settings and driver."
        ) from None
    return {"success": True, "schemas": schemas}


def _put(
    request: Request, body: ConnectionBody, name: str | None = None
) -> dict[str, Any]:
    if external(request):
        raise HTTPException(409, "Sources are managed at startup")
    data = body.connection
    database = data.get("database")
    if not isinstance(database, str) or not database.strip() or not data.get("type"):
        raise HTTPException(422, "Database and type are required")
    if name is not None and database != name:
        raise HTTPException(422, "Cannot change a connection's identity")
    with write_transaction():
        current = next(
            (r for r in connections.list_connections() if r["database"] == database),
            None,
        )
        if name is None and current:
            raise HTTPException(409, "Connection already exists")
        if name is not None and not current:
            raise HTTPException(404, "Unknown connection")
        if current and current.get("type") != data.get("type"):
            raise HTTPException(422, "Cannot change connection type")
        try:
            connections.insert_connection(
                database_name=database, connection=json.dumps(data)
            )
        except ValueError:
            raise HTTPException(
                422,
                "Only connection metadata can be saved. Supply source credentials at startup.",
            ) from None
        if current != data:
            save("pending_ingest:" + database, datetime.now(UTC).isoformat())
    return {"data": _present(data)}


@router.post("/connections", response_model=ConnectionResponse, status_code=201)
def create(request: Request, body: ConnectionBody) -> dict[str, Any]:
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
    reset.delete_all_data(database_name)
    config = application.configurations
    store().query_write(
        config.delete().where(config.c.key == "pending_ingest:" + database_name)
    )
    return {"data": {"database_name": database_name}}


@router.get("/semantic-compilation/status", response_model=SemanticStatusResponse)
def status() -> dict[str, Any]:
    return {
        "calculated": terms.semantic_layer_calculated(),
        "running": False,
        "last_success_at": history.get_last_successful_run(),
        "last_failure_at": history.get_last_failure_if_most_recent(),
    }


@router.post(
    "/semantic-compilation/reset", response_model=StatusResponse, status_code=202
)
def semantic_reset(database_name: str | None = None) -> dict[str, str]:
    if database_name is not None and not database_name.strip():
        raise HTTPException(422, "Invalid database")
    reset.delete_semantic_layer(database_name)
    save("pending_semantic_compile", datetime.now(UTC).isoformat())
    return {"status": "accepted"}
