# SPDX-FileCopyrightText: Copyright (c) 2024-2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Application persistence and bounded history loading for chat conversations."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from datetime import datetime, UTC
from sqlalchemy import select, Table, MetaData, Column, Uuid, DateTime
from auto_ontology.dal import application, session
from auto_ontology.dal.dialect import insert

from auto_ontology.infra.postgres import FRONTEND_SCHEMA

logger = logging.getLogger(__name__)

_MAX_HISTORY_TURNS = 5
_MAX_HISTORY_CHARS = 12_000
_MAX_QUESTION_CHARS = 2_000
_MAX_RESPONSE_CHARS = 4_000
_MAX_SQL_CHARS = 6_000


class ConversationAccessError(Exception):
    """Raised when a conversation exists but belongs to another user."""


@dataclass(frozen=True)
class ConversationTurn:
    """One completed user/assistant exchange suitable for LLM context."""

    question: str
    response: str
    sql_code: str | None = None


@dataclass(frozen=True)
class PreparedConversation:
    """Identifiers and prior history created when accepting a chat turn."""

    history: list[ConversationTurn]
    analytics_id: str


def _is_context_assistant(row: dict) -> bool:
    if row["role"] != "assistant" or row["sql_response"] is not None:
        return False
    content = (row["content"] or "").strip()
    if content.startswith("```chart") or content.startswith("```chart-carousel"):
        return False
    if content.startswith("Agent failed:") or content.startswith(
        "Agent stream failed:"
    ):
        return False
    return bool(content or row["sql_code"])


def _rows_to_history(rows: list[dict]) -> list[ConversationTurn]:
    turns: list[ConversationTurn] = []
    pending_question: str | None = None

    for row in rows:
        role = row["role"]
        if role == "user":
            pending_question = (row["content"] or "").strip()
            continue
        if pending_question and _is_context_assistant(row):
            turns.append(
                ConversationTurn(
                    question=pending_question[:_MAX_QUESTION_CHARS],
                    response=(row["content"] or "").strip()[:_MAX_RESPONSE_CHARS],
                    sql_code=(row["sql_code"] or "")[:_MAX_SQL_CHARS] or None,
                )
            )
            pending_question = None

    selected: list[ConversationTurn] = []
    used_chars = 0
    for turn in reversed(turns):
        turn_chars = len(turn.question) + len(turn.response) + len(turn.sql_code or "")
        if selected and used_chars + turn_chars > _MAX_HISTORY_CHARS:
            break
        selected.append(turn)
        used_chars += turn_chars
        if len(selected) >= _MAX_HISTORY_TURNS:
            break
    return list(reversed(selected))


def _frontend(local: Table, name: str) -> Table:
    """Reference existing Prisma tables with their native UUID keys."""
    return Table(
        name,
        _frontend_metadata,
        *(
            Column(
                c.name,
                Uuid(as_uuid=False)
                if c.name in ("id", "conversation_id")
                else DateTime(timezone=True)
                if isinstance(c.type, application.UTCDateTime)
                else c.type,
            )
            for c in local.c
        ),
    )


_frontend_metadata = MetaData(schema=FRONTEND_SCHEMA)
_pg_conversations = _frontend(application.conversations, "conversations")
_pg_messages = _frontend(application.messages, "messages")
_pg_analytics = _frontend(application.analytics, "conversation_analytics")


def _tables() -> tuple[Table, Table, Table]:
    if session.is_local():
        return application.conversations, application.messages, application.analytics
    return _pg_conversations, _pg_messages, _pg_analytics


def _add_message(
    conversation: str, user_id: str, role: str, content: str, **extra: str | None
) -> None:
    conversations, messages, _ = _tables()
    now = datetime.now(UTC)
    owned = session.store().query_write(
        conversations.update()
        .where(conversations.c.id == conversation, conversations.c.user_id == user_id)
        .values(updated_at=now)
        .returning(conversations.c.id)
    )
    if not owned:
        raise ConversationAccessError(conversation)
    session.store().query_write(
        messages.insert().values(
            id=str(uuid.uuid4()),
            conversation_id=conversation,
            role=role,
            content=content,
            created_at=now,
            **extra,
        )
    )


def prepare_conversation(
    *,
    conversation_id: uuid.UUID,
    user_id: str,
    question: str,
    source: str,
) -> PreparedConversation:
    """Verify/create a conversation, load prior turns, then persist the user turn."""

    conversations, messages, _ = _tables()
    cid = str(conversation_id)
    with session.write_transaction():
        now = datetime.now(UTC)
        session.store().query_write(
            insert(conversations)
            .values(
                id=cid,
                user_id=user_id,
                title=question[:50] or "New conversation",
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
        owned = session.store().query_read(
            select(conversations.c.id)
            .where(conversations.c.id == cid, conversations.c.user_id == user_id)
            .with_for_update()
        )
        if not owned:
            raise ConversationAccessError(cid)
        history = _rows_to_history(
            session.store().query_read(
                select(
                    messages.c.role,
                    messages.c.content,
                    messages.c.sql_code,
                    messages.c.sql_response,
                )
                .where(messages.c.conversation_id == cid)
                .order_by(messages.c.created_at, messages.c.id)
            )
        )
        _add_message(cid, user_id, "user", question)
        analytics_id = create_stateless_analytics(
            user_id=user_id, question=question, source=source
        )
    return PreparedConversation(history=history, analytics_id=analytics_id)


def persist_assistant_result(
    *,
    conversation_id: uuid.UUID,
    user_id: str,
    analytics_id: str,
    response: str,
    sql_code: str | None,
    target_db: str | None = None,
) -> None:
    """Persist one final assistant turn and complete its analytics row.

    *target_db* is the catalog database the answer was produced against. It is
    left ``None`` for a run that failed, so a stored database means the turn
    holds an answer rather than an error message.
    """

    with session.write_transaction():
        _add_message(
            str(conversation_id),
            user_id,
            "assistant",
            response,
            sql_code=sql_code,
            target_db=target_db,
        )
        persist_analytics_result(
            analytics_id=analytics_id,
            user_id=user_id,
            response=response,
            sql_code=sql_code,
            target_db=target_db,
        )


def persist_result_message(
    *,
    conversation_id: uuid.UUID,
    user_id: str,
    content: str,
    sql_response: str | None,
) -> None:
    """Persist the chart/table bubble ("Message 2") for a completed turn.

    Called unconditionally from ``_pump`` so this bubble is guaranteed to
    exist — same guarantee ``persist_assistant_result`` already gives the
    SQL answer — instead of depending on a browser tab staying around to
    ask for it.
    """

    with session.write_transaction():
        _add_message(
            str(conversation_id),
            user_id,
            "assistant",
            content,
            sql_response=sql_response,
        )


def create_stateless_analytics(*, user_id: str, question: str, source: str) -> str:
    """Create analytics for an authenticated one-shot request."""

    _, _, analytics = _tables()
    analytics_id = str(uuid.uuid4())
    session.store().query_write(
        analytics.insert().values(
            id=analytics_id,
            user_id=user_id,
            source=source,
            question=question,
            question_timestamp=datetime.now(UTC),
        )
    )
    return analytics_id


def persist_analytics_result(
    *,
    analytics_id: str,
    user_id: str,
    response: str,
    sql_code: str | None,
    target_db: str | None = None,
) -> None:
    """Complete an analytics row for a stateless authenticated request.

    *target_db* follows :func:`persist_assistant_result`.
    """

    _, _, analytics = _tables()
    session.store().query_write(
        analytics.update()
        .where(analytics.c.id == analytics_id, analytics.c.user_id == user_id)
        .values(
            response=response,
            sql=sql_code,
            target_db=target_db,
            response_timestamp=datetime.now(UTC),
        )
    )


__all__ = [
    "ConversationAccessError",
    "ConversationTurn",
    "PreparedConversation",
    "create_stateless_analytics",
    "persist_analytics_result",
    "persist_assistant_result",
    "persist_result_message",
    "prepare_conversation",
]
