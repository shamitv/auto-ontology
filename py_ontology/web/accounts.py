# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local credentials. Hashing runs outside SQLite write transactions."""

from __future__ import annotations

import hashlib
import re
import secrets
from collections import deque
from datetime import UTC, datetime, timedelta
from functools import cache
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException
from sqlalchemy import select

from auto_ontology.dal.application import sessions, tokens, users
from auto_ontology.dal.session import store, write_transaction

PASSWORD = PasswordHasher()
SESSION_AGE = timedelta(hours=12)
_hash_slots = BoundedSemaphore(2)


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def address(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Enter a valid email address")
    return email


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 1024:
        raise ValueError("Use a password of 12 to 1024 characters")
    with _hash_slots:
        return PASSWORD.hash(password)


@cache
def _dummy() -> str:
    return hash_password(secrets.token_urlsafe(32))


def matches(encoded: str | None, password: str) -> bool:
    target = encoded or _dummy()
    try:
        with _hash_slots:
            return PASSWORD.verify(target, password) and bool(encoded)
    except (ValueError, VerificationError):
        return False


def bootstrap(email: str | None, password: str | None) -> bool:
    """Return False only if the owner still needs to provide credentials."""
    exists = select(users.c.id).limit(1)
    if store().query_read(exists):
        return True
    if not email or not password:
        return False
    email = address(email)
    encoded = hash_password(password)
    with write_transaction():
        if not store().query_read(exists):
            store().query_write(
                users.insert().values(
                    email=email,
                    name=email.split("@")[0],
                    role="admin",
                    password_hash=encoded,
                )
            )
    return True


def revoke(user_id: str) -> None:
    with write_transaction():
        store().query_write(sessions.delete().where(sessions.c.user_id == user_id))
        store().query_write(
            tokens.update()
            .where(tokens.c.user_id == user_id, tokens.c.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )


def public_user(row: dict[str, Any]) -> dict[str, Any]:
    return {
        k: row[k]
        for k in (
            "id",
            "email",
            "name",
            "role",
            "banned",
            "image",
            "birthday",
            "created_at",
            "updated_at",
        )
    }


class LoginThrottle:
    """Bound both per-account and total work for a single loopback listener."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.attempts: deque[tuple[float, str]] = deque()

    def check(self, email: str) -> None:
        with self.lock:
            now = monotonic()
            while self.attempts and self.attempts[0][0] <= now - 60:
                self.attempts.popleft()
            if (
                len(self.attempts) >= 60
                or sum(e == email for _, e in self.attempts) >= 6
            ):
                raise HTTPException(
                    429,
                    "Too many attempts. Try again later.",
                    headers={"Retry-After": "60"},
                )
            self.attempts.append((now, email))


def authenticate(email: str, password: str) -> tuple[dict[str, Any], str]:
    denied = HTTPException(401, "Invalid email or password")
    rows = store().query_read(select(users).where(users.c.email == email))
    row = rows[0] if rows else {}
    if not matches(row.get("password_hash"), password) or row["banned"]:
        raise denied
    secret = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    with write_transaction():
        # A concurrent reset or ban may have taken place during Argon2 verification.
        current = store().query_read(
            select(users).where(
                users.c.id == row["id"],
                ~users.c.banned,
                users.c.password_hash == row["password_hash"],
            )
        )
        if not current:
            raise denied
        store().query_write(sessions.delete().where(sessions.c.expires_at <= now))
        store().query_write(
            sessions.insert().values(
                user_id=row["id"],
                token_hash=digest(secret),
                expires_at=now + SESSION_AGE,
            )
        )
    return public_user(current[0]), secret
