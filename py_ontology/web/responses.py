# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Explicit web response fields. SQLite password and token hashes stay private."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class UserSummary(BaseModel):
    id: str
    email: str
    name: str
    role: Literal["admin", "viewer"]
    image: str | None


class Account(UserSummary):
    birthday: str | None
    banned: bool
    created_at: datetime
    updated_at: datetime


class Session(BaseModel):
    user: Account
    permissions: list[str]
    csrf_token: str
    features: dict[str, bool]


class TokenInfo(BaseModel):
    id: str
    name: str
    start: str | None
    enabled: bool
    created_at: datetime
    expires_at: datetime | None
    last_request: datetime | None


class IssuedToken(TokenInfo):
    token: str


class InvitationLink(BaseModel):
    email: str
    url: str
    expires_at: datetime


class PendingInvitation(BaseModel):
    name: str
    role: Literal["viewer", "admin"]
    kind: Literal["invite", "reset"]
    status: Literal["active", "expired"]
    url: None
    id: str
    email: str
    target_user_id: str | None
    created_at: datetime
    expires_at: datetime


class Conversation(BaseModel):
    id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class Turn(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    sql_code: str | None
    sql_response: str | None
    target_db: str | None = None
    created_at: datetime


class Transcript(Conversation):
    messages: list[Turn]


class Activity(BaseModel):
    id: str
    user_id: str
    user: UserSummary
    source: str
    question: str
    question_timestamp: datetime
    response: str | None
    response_timestamp: datetime | None
    sql: str | None


class Report(BaseModel):
    data: list[Activity]
    total: int


class Prompt(BaseModel):
    id: str
    content: str


class Acronym(BaseModel):
    id: str
    name: str
    description: str
    created_at: datetime
    updated_at: datetime
