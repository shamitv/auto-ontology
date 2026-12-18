# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Account administration and one-use, owner-issued invitation links."""

import base64
import binascii
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from auto_ontology.dal.application import invitations as tickets
from auto_ontology.dal.application import users
from auto_ontology.dal.session import store, write_transaction
from py_ontology.web import accounts
from py_ontology.web import responses as out
from py_ontology.web.signin import Input

router = APIRouter()
Role = Literal["admin", "viewer"]


class Password(Input):
    password: str = Field(min_length=12, max_length=1024, repr=False)


class Create(Password):
    email: str
    name: str = Field(min_length=1, max_length=128)
    role: Role = "viewer"


class AccountUpdate(Input):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    role: Role | None = None
    banned: bool | None = None


class Profile(Input):
    name: str | None = Field(default=None, max_length=128)
    birthday: str | None = Field(default=None, max_length=10)
    image: str | None = Field(default=None, max_length=1400000)


class ChangePassword(Password):
    current_password: str = Field(max_length=1024, repr=False)


class Invitation(Input):
    email: str
    name: str | None = Field(default=None, max_length=128)
    role: Literal["viewer"] = "viewer"


class Reset(Input):
    userId: str


class Accept(Password):
    name: str | None = Field(default=None, max_length=128)


def _email(email: str) -> str:
    try:
        return accounts.address(email)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


def _get(user_id: str) -> dict[str, Any]:
    rows = store().query_read(select(users).where(users.c.id == user_id))
    if not rows:
        raise HTTPException(404, "Unknown user")
    return rows[0]


def _create(email: str, name: str, encoded: str, role: Role) -> dict[str, Any]:
    if not name.strip():
        raise HTTPException(400, "A name is required")
    try:
        row = store().query_write(
            users.insert()
            .values(name=name.strip(), email=email, password_hash=encoded, role=role)
            .returning(users)
        )[0]
    except IntegrityError:
        raise HTTPException(409, "Account already exists") from None
    return accounts.public_user(row)


@router.get("/users", response_model=dict[str, list[out.Account]])
def directory() -> dict[str, Any]:
    return {
        "users": [
            accounts.public_user(row)
            for row in store().query_read(select(users).order_by(users.c.email))
        ]
    }


@router.post("/users", status_code=201, response_model=out.Account)
def create(body: Create) -> dict[str, Any]:
    return _create(
        _email(body.email), body.name, accounts.hash_password(body.password), body.role
    )


def _protect_last_admin() -> None:
    if not store().query_read(
        select(users.c.id)
        .where(
            users.c.role == "admin", ~users.c.banned, users.c.password_hash.is_not(None)
        )
        .limit(1)
    ):
        raise HTTPException(409, "Cannot remove the last active administrator")


@router.patch("/users/{user_id}", response_model=out.Account)
def update(user_id: str, body: AccountUpdate) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True)
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(400, "A name is required")
    if not changes:
        raise HTTPException(400, "A name, role or account status is required")
    with write_transaction():
        _get(user_id)
        row = store().query_write(
            users.update()
            .where(users.c.id == user_id)
            .values(**changes, updated_at=datetime.now(UTC))
            .returning(users)
        )[0]
        _protect_last_admin()
        if row["banned"]:
            accounts.revoke(user_id)
            store().query_write(
                tickets.delete().where(tickets.c.target_user_id == user_id)
            )
        return accounts.public_user(row)


@router.delete("/users/{user_id}")
def delete(user_id: str) -> dict[str, str]:
    with write_transaction():
        _get(user_id)
        store().query_write(users.delete().where(users.c.id == user_id))
        _protect_last_admin()
    return {"id": user_id}


def _raster(value: str) -> tuple[str, bytes]:
    header, _, data = value.partition(",")
    types = {
        "image/png": b"\x89PNG\r\n\x1a\n",
        "image/jpeg": b"\xff\xd8\xff",
        "image/gif": b"GIF8",
        "image/webp": b"RIFF",
    }
    for kind, magic in types.items():
        if header == f"data:{kind};base64":
            try:
                raw = base64.b64decode(data, validate=True)
                if raw.startswith(magic) and (
                    kind != "image/webp" or raw[8:12] == b"WEBP"
                ):
                    return kind, raw
            except (ValueError, binascii.Error):
                break
    raise HTTPException(400, "Expected a raster profile image")


@router.patch("/auth/profile", response_model=out.Account)
def profile(body: Profile, request: Request) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    if "name" in values and not (body.name or "").strip():
        raise HTTPException(400, "A name is required")
    if body.image is not None:
        _raster(body.image)
    if body.birthday is not None:
        try:
            datetime.strptime(body.birthday, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(400, "Invalid birthday") from None
    with write_transaction():
        row = store().query_write(
            users.update()
            .where(users.c.id == request.state.user_id)
            .values(**values, updated_at=datetime.now(UTC))
            .returning(users)
        )[0]
        return accounts.public_user(row)


@router.get(
    "/users/{user_id}/photo",
    response_class=Response,
    responses={
        200: {
            "content": {
                media: {"schema": {"type": "string", "format": "binary"}}
                for media in ("image/png", "image/jpeg", "image/gif", "image/webp")
            }
        }
    },
)
def photo(user_id: str) -> Response:
    image = _get(user_id)["image"]
    if not image:
        raise HTTPException(404, "No profile picture")
    kind, data = _raster(image)
    return Response(data, media_type=kind)


def _replace_password(user_id: str, encoded: str) -> None:
    store().query_write(
        users.update()
        .where(users.c.id == user_id)
        .values(password_hash=encoded, updated_at=datetime.now(UTC))
    )
    accounts.revoke(user_id)
    store().query_write(tickets.delete().where(tickets.c.target_user_id == user_id))


@router.post("/auth/change-password")
def change_password(request: Request, body: ChangePassword) -> dict[str, bool]:
    user_id = request.state.user_id
    old = _get(user_id)["password_hash"]
    request.app.state.throttle.check(request.state.account["email"])
    if not accounts.matches(old, body.current_password):
        raise HTTPException(403, "Incorrect password")
    encoded = accounts.hash_password(body.password)
    with write_transaction():
        if _get(user_id)["password_hash"] != old:
            raise HTTPException(409, "Credentials changed")
        _replace_password(user_id, encoded)
    return {"success": True}


def _issue(
    request: Request, email: str, target: str | None = None, *, name: str | None = None
) -> dict[str, Any]:
    secret = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(hours=1 if target else 24)
    store().query_write(tickets.delete().where(tickets.c.email == email))
    store().query_write(
        tickets.insert().values(
            email=email,
            name=name,
            created_by=request.state.user_id,
            target_user_id=target,
            expires_at=expires,
            token_hash=accounts.digest(secret),
        )
    )
    return {
        "email": email,
        "expires_at": expires,
        "url": f"{request.base_url}invite/{secret}",
    }


@router.get("/invitations", response_model=dict[str, list[out.PendingInvitation]])
def pending() -> dict[str, Any]:
    rows = store().query_read(
        select(
            tickets.c.id,
            tickets.c.email,
            tickets.c.name,
            tickets.c.expires_at,
            tickets.c.target_user_id,
            tickets.c.created_at,
            users.c.role,
            users.c.name.label("account_name"),
        )
        .select_from(tickets.outerjoin(users, tickets.c.target_user_id == users.c.id))
        .where(tickets.c.accepted_at.is_(None))
        .order_by(tickets.c.created_at.desc())
    )
    now = datetime.now(UTC)
    return {
        "invitations": [
            {
                **row,
                "name": row["account_name"]
                or row["name"]
                or row["email"].split("@")[0],
                "kind": "reset" if row["target_user_id"] else "invite",
                "role": row["role"] or "viewer",
                "status": "active" if row["expires_at"] > now else "expired",
                "url": None,  # Only the digest survives issue.
            }
            for row in rows
        ]
    }


@router.post("/invitations", status_code=201, response_model=out.InvitationLink)
def invite(body: Invitation, request: Request) -> dict[str, Any]:
    email = _email(body.email)
    with write_transaction():
        if store().query_read(select(users.c.id).where(users.c.email == email)):
            raise HTTPException(409, "Account already exists")
        return _issue(request, email, name=(body.name or "").strip() or None)


@router.post("/invitations/reset", status_code=201, response_model=out.InvitationLink)
def reset(body: Reset, request: Request) -> dict[str, Any]:
    with write_transaction():
        target = _get(body.userId)
        if target["banned"] or body.userId == request.state.user_id:
            raise HTTPException(
                400,
                "Use change-password for your own account. Disabled accounts cannot reset.",
            )
        return _issue(request, target["email"], body.userId)


@router.delete("/invitations/{token}")
def cancel(token: str) -> dict[str, bool]:
    if not store().query_write(
        tickets.delete()
        .where(
            (tickets.c.id == token) | (tickets.c.token_hash == accounts.digest(token))
        )
        .returning(tickets.c.id)
    ):
        raise HTTPException(404, "Unknown invitation")
    return {"success": True}


@router.post("/invitations/{token}/accept")
def accept(token: str, body: Accept) -> dict[str, str]:
    def valid() -> Any:
        return (
            (tickets.c.token_hash == accounts.digest(token))
            & tickets.c.accepted_at.is_(None)
            & (tickets.c.expires_at > datetime.now(UTC))
        )

    invalid = HTTPException(400, "Invalid or expired invitation")
    if not store().query_read(select(tickets.c.id).where(valid())):
        raise invalid
    encoded = accounts.hash_password(body.password)
    with write_transaction():
        rows = store().query_write(tickets.delete().where(valid()).returning(tickets))
        if not rows:
            raise invalid
        row = rows[0]
        target = row["target_user_id"]
        if target:
            if _get(target)["banned"]:
                raise invalid
            _replace_password(target, encoded)
        else:
            _create(
                row["email"],
                body.name or row["name"] or row["email"].split("@")[0],
                encoded,
                "viewer",
            )
        return {"email": row["email"]}
