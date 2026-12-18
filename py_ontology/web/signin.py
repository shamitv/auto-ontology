# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Browser sessions and owner-scoped API tokens."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from auto_ontology.infra.feature_flags import is_flag_enabled
from auto_ontology.dal.application import sessions, tokens
from auto_ontology.dal.session import store
from auto_ontology.server.users.permissions import permissions_for_role
from py_ontology.web import responses as out
from py_ontology.web.accounts import SESSION_AGE, authenticate, digest
from py_ontology.web.security import COOKIE, csrf

router = APIRouter()


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Credentials(Input):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024, repr=False)


class NewToken(Input):
    name: str = Field(min_length=1, max_length=64)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


def info(user: dict[str, Any], secret: str) -> dict[str, Any]:
    permissions = [
        p for p in permissions_for_role(user["role"]) if not p.startswith("sso:")
    ]
    return {
        "user": user,
        "permissions": permissions,
        "csrf_token": csrf(secret),
        "features": {
            k: is_flag_enabled(k)
            for k in ("custom_analysis_enabled", "visualization_enabled")
        },
    }


@router.post("/auth/sign-in/email", response_model=out.Session)
def login(body: Credentials, request: Request, response: Response) -> dict[str, Any]:
    email = body.email.strip().lower()
    request.app.state.throttle.check(email)
    user, secret = authenticate(email, body.password)
    response.set_cookie(
        COOKIE,
        secret,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        max_age=int(SESSION_AGE.total_seconds()),
    )
    return info(user, secret)


@router.get("/auth/session", response_model=out.Session)
def session(request: Request) -> dict[str, Any]:
    return info(request.state.account, request.cookies[COOKIE])


@router.post("/auth/sign-out")
def logout(request: Request, response: Response) -> dict[str, bool]:
    store().query_write(
        sessions.delete().where(
            sessions.c.token_hash == digest(request.cookies[COOKIE])
        )
    )
    response.delete_cookie(
        COOKIE, httponly=True, secure=request.url.scheme == "https", samesite="strict"
    )
    return {"success": True}


def summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "enabled": row["revoked_at"] is None
        and (not row["expires_at"] or row["expires_at"] > datetime.now(UTC)),
        "start": None,
        "last_request": None,
    }


@router.get("/api-tokens", response_model=list[out.TokenInfo])
def list_keys(request: Request) -> list[dict[str, Any]]:
    return [
        summary(row)
        for row in store().query_read(
            select(tokens)
            .where(
                tokens.c.user_id == request.state.user_id, tokens.c.revoked_at.is_(None)
            )
            .order_by(tokens.c.created_at.desc())
        )
    ]


@router.post("/api-tokens", status_code=201, response_model=out.IssuedToken)
def create_key(body: NewToken, request: Request) -> dict[str, Any]:
    if not body.name.strip():
        raise HTTPException(400, "A token name is required")
    raw = "auto_ontology_" + secrets.token_urlsafe(32)
    expires = (
        datetime.now(UTC) + timedelta(days=body.expires_in_days)
        if body.expires_in_days
        else None
    )
    row = store().query_write(
        tokens.insert()
        .values(
            user_id=request.state.user_id,
            name=body.name.strip(),
            token_hash=digest(raw),
            expires_at=expires,
        )
        .returning(tokens)
    )[0]
    return {**summary(row), "token": raw}


@router.delete("/api-tokens/{id}")
def revoke_key(id: str, request: Request) -> dict[str, str]:
    if not store().query_write(
        tokens.update()
        .where(
            tokens.c.user_id == request.state.user_id,
            tokens.c.id == id,
            tokens.c.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
        .returning(tokens.c.id)
    ):
        raise HTTPException(404, "Unknown token")
    return {"id": id}
