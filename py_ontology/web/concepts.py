# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Review and publish documentation concepts without changing catalog semantics."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from auto_ontology.dal import concepts, documentation as docs
from auto_ontology.dal.scope_lock import share_scope
from auto_ontology.dal.session import write_transaction
from py_ontology.web.documentation import Database, Row, _check, _jobs, _viewer_tables

router = APIRouter(prefix="/documentation/concepts")


class ConceptDecision(Database):
    id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=128)
    published_version: str = Field(max_length=128)
    action: Literal["approve", "edit", "reject", "restore"]
    reason: str = Field(default="", max_length=500)
    definition: str | None = Field(default=None, min_length=1, max_length=2000)
    name: str | None = Field(default=None, min_length=1, max_length=512)
    keep_links: list[int] | None = Field(default=None, min_length=1, max_length=4096)
    restore_version: str | None = Field(default=None, min_length=1, max_length=128)


def _read(request: Request, database_name: str) -> list[Row]:
    _check(request, database_name)
    try:
        # Repeat the visibility check in the same transaction as the read.
        # Do not take the job coordinator lock while holding a database lock.
        with write_transaction():
            allowed = _viewer_tables(request)
            scope = docs.catalog(database_name)
            if allowed is not None:
                ids = {t["id"] for t in scope["tables"]}
                if not ids or not ids <= allowed:
                    raise HTTPException(404, "Unknown SQLite source")
            items = concepts.read(
                database_name, admin=request.state.account["role"] == "admin"
            )
            # Catalog navigation is instance-local. Keep identifiers out of
            # the portable links to avoid stale links after reimport.
            paths = {}
            for table in scope["tables"]:
                base = [scope["database_id"], table["schema_id"], table["id"]]
                ref = (table["schema_name"], table["name"])
                paths[*ref, None] = "|".join(base)
                for column in table["columns"]:
                    paths[*ref, column["name"]] = "|".join([*base, column["id"]])
            for entry in items:
                for field in ("proposed", "published"):
                    payload = entry.get(field)
                    if payload:
                        for link in payload["links"]:
                            link["focus"] = paths[
                                link["schema"], link["table"], link["column"]
                            ]
            return items
    except docs.Conflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("")
def list_concepts(request: Request, database_name: str) -> dict[str, list[Row]]:
    return {"items": _read(request, database_name)}


@router.get("/{concept_id}")
def concept(request: Request, database_name: str, concept_id: str) -> Row:
    for entry in _read(request, database_name):
        if entry["id"] == concept_id:
            return entry
    raise HTTPException(404, "Unknown concept")


@router.get("/{concept_id}/history")
def concept_history(
    request: Request, database_name: str, concept_id: str
) -> dict[str, list[Row]]:
    return {"items": concept(request, database_name, concept_id)["history"]}


@router.post("/decision")
def decide_concept(request: Request, body: ConceptDecision) -> dict[str, bool]:
    name = body.database_name
    try:
        with _jobs(request).dictionary_edit(name), share_scope(name):
            concepts.decide(
                name,
                body.id,
                actor=request.state.user_id,
                **body.model_dump(exclude={"database_name", "id"}),
            )
    except docs.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError:
        raise HTTPException(422, "Invalid glossary decision") from None
    return {"saved": True}
