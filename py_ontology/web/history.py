# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Browser conversations and admin analytics share the chat worker's SQLite rows."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import func, select

from auto_ontology.dal.application import (
    analytics as events,
)
from auto_ontology.dal.application import (
    conversations as chats,
)
from auto_ontology.dal.application import (
    messages,
    users,
)
from auto_ontology.dal.session import store, write_transaction
from py_ontology.web import responses as out
from py_ontology.web.authors import photo_url
from py_ontology.web.signin import Input

router = APIRouter()
MESSAGE_FIELDS = (
    messages.c.id,
    messages.c.conversation_id,
    messages.c.role,
    messages.c.content,
    messages.c.sql_code,
    messages.c.sql_response,
    messages.c.target_db,
    messages.c.created_at,
)


class Title(Input):
    title: str


class Create(Title):
    title: str = ""


class Message(Input):
    role: Literal["user", "assistant"]
    content: str
    sql_code: str | None = None
    sql_response: str | None = None


def _owned(request: Request, id: UUID) -> Any:
    return (chats.c.id == str(id)) & (chats.c.user_id == request.state.user_id)


def _one(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        raise HTTPException(404, "Conversation not found")
    return rows[0]


@router.get("/conversations", response_model=list[out.Conversation])
def conversations(request: Request) -> list[dict[str, Any]]:
    return store().query_read(
        select(chats)
        .where(chats.c.user_id == request.state.user_id)
        .order_by(chats.c.created_at.desc(), chats.c.id)
    )


@router.post("/conversations", status_code=201, response_model=out.Conversation)
def create_chat(request: Request, body: Create) -> dict[str, Any]:
    now = datetime.now(UTC)
    return _one(
        store().query_write(
            chats.insert()
            .values(
                user_id=request.state.user_id,
                title=body.title,
                created_at=now,
                updated_at=now,
            )
            .returning(chats)
        )
    )


@router.get("/conversations/{id}", response_model=out.Transcript)
def get_chat(request: Request, id: UUID) -> dict[str, Any]:
    chat = _one(store().query_read(select(chats).where(_owned(request, id))))
    turns = store().query_read(
        select(*MESSAGE_FIELDS)
        .select_from(messages.join(chats))
        .where(_owned(request, id))
        .order_by(messages.c.created_at, messages.c.id)
    )
    return {**chat, "messages": turns}


@router.patch("/conversations/{id}", response_model=out.Conversation)
def rename_chat(request: Request, id: UUID, body: Title) -> dict[str, Any]:
    return _one(
        store().query_write(
            chats.update()
            .where(_owned(request, id))
            .values(title=body.title, updated_at=datetime.now(UTC))
            .returning(chats)
        )
    )


@router.delete("/conversations/{id}", status_code=204)
def delete_chat(request: Request, id: UUID) -> Response:
    _one(
        store().query_write(
            chats.delete().where(_owned(request, id)).returning(chats.c.id)
        )
    )
    return Response(status_code=204)


@router.post("/conversations/{id}/messages", status_code=201, response_model=out.Turn)
def append_message(request: Request, id: UUID, body: Message) -> dict[str, Any]:
    with write_transaction():
        now = datetime.now(UTC)
        _one(
            store().query_write(
                chats.update()
                .where(_owned(request, id))
                .values(updated_at=now)
                .returning(chats.c.id)
            )
        )
        return _one(
            store().query_write(
                messages.insert()
                .values(conversation_id=str(id), created_at=now, **body.model_dump())
                .returning(*MESSAGE_FIELDS)
            )
        )


@router.get("/analytics", response_model=out.Report)
def analytics(
    skip: int = Query(0, ge=0), limit: int | None = Query(None, ge=0)
) -> dict[str, Any]:
    recent = events.c.question_timestamp >= datetime.now(UTC) - timedelta(days=30)
    total = store().query_read(
        select(func.count().label("n")).select_from(events).where(recent)
    )[0]["n"]
    rows = store().query_read(
        select(
            events.c.id,
            events.c.source,
            events.c.user_id,
            events.c.question,
            events.c.question_timestamp,
            events.c.response,
            events.c.response_timestamp,
            events.c.sql,
            users.c.name,
            users.c.email,
            users.c.role,
            users.c.image,
            users.c.updated_at,
        )
        .select_from(events.join(users))
        .where(recent)
        .order_by(events.c.question_timestamp.desc(), events.c.id)
        .offset(skip)
        .limit(limit)
    )
    data = []
    for row in rows:
        item = dict(row)
        user = {
            key: item.pop(key)
            for key in ("name", "email", "role", "image", "updated_at")
        }
        user["id"] = row["user_id"]
        user["image"] = photo_url(user)
        del user["updated_at"]
        data.append({**item, "user": user})
    return {"data": data, "total": total}
