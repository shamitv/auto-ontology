# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Access-controlled local dictionary, decisions and sample-free downloads."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import select

from auto_ontology.dal import documentation as dal, schema as s, users
from auto_ontology.dal.scope_lock import share_scope
from auto_ontology.dal.session import store
from py_ontology._jobs import Coordinator
from py_ontology.web.signin import Input

router = APIRouter(prefix="/documentation")
Row = dict[str, Any]


class Database(Input):
    database_name: str = Field(min_length=1, max_length=512)


class Refresh(Database):
    enabled: bool
    include_examples: bool = False


class Decision(Database):
    target_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=128)
    action: Literal["approve", "edit", "reject", "restore"]
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    reason: str = Field(default="", max_length=500)


class Export(Database):
    revision: str | None = Field(default=None, min_length=1, max_length=256)
    format: Literal["native", "ossie"]


def _jobs(request: Request) -> Coordinator:
    jobs = getattr(request.app.state, "coordinator", None)
    if jobs is None:
        raise HTTPException(503, "No local job scheduler")
    return jobs


def _viewer_tables(request: Request) -> set[str] | None:
    if request.state.account["role"] == "admin":
        return None
    # A dictionary can include facts from other tables. Use the entire source's
    # visibility as the boundary, even if only one field is being displayed.
    read = store().query_read
    if not read(select(s.zone.c.id).limit(1)):
        return None
    member = s.zone__member
    group = s.user_group__member
    uid = request.state.user_id
    groups = select(group.c.group_id).where(group.c.user_id == uid)
    ids = read(
        select(member.c.zone_id)
        .select_from(member.join(s.zone))
        .where(
            s.zone.c.enabled,
            (member.c.member_id == uid) | member.c.member_id.in_(groups),
        )
    )
    return users.resolve_accessible_catalog_ids([r["zone_id"] for r in ids])[
        "table_ids"
    ]


@router.get("")
def sources(request: Request) -> dict[str, list[Row]]:
    allowed = _viewer_tables(request)
    result = []
    for item in _jobs(request).dictionary_sources():
        if allowed is not None:
            try:
                scope = dal.catalog(item["name"])
            except dal.Conflict:
                continue
            ids = {t["id"] for t in scope["tables"]}
            if not ids or not ids <= allowed:
                continue
        if request.state.account["role"] != "admin":
            item = {
                key: item[key]
                for key in ("name", "state", "enabled", "include_examples")
            }
        result.append(item)
    return {"sources": result}


def _check(request: Request, name: str) -> None:
    if not any(item["name"] == name for item in sources(request)["sources"]):
        raise HTTPException(404, "Unknown SQLite source")


def _item(batch: Row, item: Row, admin: bool) -> Row:
    return dict(
        target_id=item["target_id"],
        table=batch["name"],
        column=None if item["kind"] == "table" else item["name"],
        kind=item["kind"],
        original=item["original"] if admin else "",
        text=item["text"],
        status=("stale" if item["stale"] else item["status"]) if admin else "reviewed",
        basis=item.get("basis", "unresolved") if admin else "approved",
        issue=item.get("issue", "") if admin else "",
        version=item["version"] if admin else "",
        decision=item["decision"],
        protected=item["protected"] or not admin,
        observed_at=batch["observed_at"],
        history=item["history"] if admin else [],
        evidence={
            k: batch["evidence"][k]
            for k in item.get("refs", [])
            if k in batch["evidence"]
        }
        if admin
        else {},
    )


@router.get("/dictionary")
def dictionary(request: Request, database_name: str) -> Row:
    _check(request, database_name)
    admin = request.state.account["role"] == "admin"
    value = dal.read(database_name)
    items = []
    for batch in value["tables"]:
        for item in (*batch["proposals"], *batch["rules"]):
            if not admin and (
                item["decision"] not in ("approve", "edit")
                or item["stale"]
                or item["kind"] == "rule"
            ):
                continue
            items.append(_item(batch, item, admin))
    return dict(run=value["run"] if admin else None, items=items)


@router.post("/refresh", status_code=202)
def refresh(request: Request, body: Refresh) -> dict[str, bool]:
    _jobs(request).document(
        body.database_name, enabled=body.enabled, include_examples=body.include_examples
    )
    return {"enabled": body.enabled}


@router.post("/decision")
def decide(request: Request, body: Decision) -> dict[str, bool]:
    if (body.action == "edit") != (body.text is not None):
        raise HTTPException(422, "Supply text only for an edit")
    jobs = _jobs(request)
    name = body.database_name
    try:
        with jobs.dictionary_edit(name):
            with share_scope(name):
                changed = dal.decide(
                    name,
                    body.target_id,
                    version=body.version,
                    actor=request.state.user_id,
                    action=body.action,
                    text=body.text,
                    reason=body.reason,
                )
            if changed:
                jobs.enqueue(name, rebuild=True)
    except dal.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError:
        raise HTTPException(422, "Invalid definition or decision") from None
    return dict(saved=True, indexing=changed)


@router.get("/preflight")
def preflight(request: Request, database_name: str) -> Row:
    from py_ontology.documentation import export

    _check(request, database_name)
    try:
        return export.report(database_name)
    except dal.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    except export.ExportError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/export")
def download(request: Request, body: Export) -> Response:
    from py_ontology.documentation import export

    _check(request, body.database_name)
    try:
        content = export.export(body.database_name, body.format, revision=body.revision)
    except dal.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    except export.ExportError as exc:
        raise HTTPException(422, str(exc)) from None
    kind = "yaml" if body.format == "native" else "zip"
    return Response(
        content,
        media_type="application/" + kind,
        headers={"Content-Disposition": f'attachment; filename="dictionary.{kind}"'},
    )
