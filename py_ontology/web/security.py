# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Authorize each matched operation before parsing JSON or multipart uploads."""

from __future__ import annotations

import hmac
import json
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import or_, select
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from auto_ontology.dal.application import sessions, tokens, users
from auto_ontology.dal.session import store
from auto_ontology.server.users.permissions import permissions_for_role
from py_ontology import _secrets
from py_ontology.web import authors
from py_ontology.web.accounts import LoginThrottle, digest, public_user

POLICY = json.loads(
    files("py_ontology.web").joinpath("permissions.json").read_text(encoding="utf-8")
)
COOKIE = "py_ontology_session"


def csrf(secret: str) -> str:
    return digest("csrf:" + secret)


def authorize(request: Request, permission: str) -> None:
    from auto_ontology.dal.session import is_local

    if not is_local():
        raise HTTPException(503, "Local instance unavailable")
    safe = request.method in ("GET", "HEAD")
    if permission == "public":
        # Public writes (login and invitation redemption) require a non-simple
        # request. Cross-origin preflights are never granted.
        if (
            not safe
            and request.headers.get("content-type", "").split(";")[0].strip().lower()
            != "application/json"
        ):
            raise HTTPException(415, "JSON required")
        return
    headers = request.headers
    auth = headers.get("authorization")
    api_key = headers.get("x-api-key")
    denied = HTTPException(401, "Authentication required")
    if auth is not None:
        scheme, _, value = auth.partition(" ")
        if scheme.lower() != "bearer" or api_key is not None:
            raise denied
        api_key = value
    now = datetime.now(UTC)
    if api_key is not None:
        if not api_key.startswith("auto_ontology_"):
            raise denied
        source = tokens
        secret = api_key
        valid = [
            tokens.c.revoked_at.is_(None),
            or_(tokens.c.expires_at.is_(None), tokens.c.expires_at > now),
        ]
    else:
        source = sessions
        secret = request.cookies.get(COOKIE, "")
        valid = [sessions.c.expires_at > now]
    if not secret or len(secret) > 256:
        raise denied
    rows = store().query_read(
        select(users)
        .select_from(users.join(source))
        .where(source.c.token_hash == digest(secret), ~users.c.banned, *valid)
    )
    if not rows:
        raise denied
    account = public_user(rows[0])
    resource = permission.split(":")[0]
    if (
        resource in {"session", "user", "apiToken", "modelSettings"}
        and source is tokens
    ):
        raise HTTPException(403, "Sign in with a browser session")
    if (
        source is sessions
        and not safe
        and not hmac.compare_digest(
            headers.get("x-csrf-token", "").encode(), csrf(secret).encode()
        )
    ):
        raise HTTPException(403, "Invalid CSRF token")
    if resource in {"user", "modelSettings"}:
        allowed = account["role"] == "admin"
    else:
        allowed = resource == "session" or permission in permissions_for_role(
            account["role"]
        )
    if not allowed:
        raise HTTPException(403, "Permission denied")
    request.state.account = account
    request.state.user_id = account["id"]
    request.state.api_token = source is tokens


class ProtectedRoute(APIRoute):
    def get_route_handler(self) -> Any:
        (method,) = self.methods
        key = f"{method} {self.path}"
        if key not in POLICY:
            raise RuntimeError(f"Missing access policy for {key}")
        permission = POLICY[key]
        grant: str | dict[str, list[str]] = "public"
        if permission != "public":
            resource, action = permission.split(":")
            grant = {resource: [action]}
        self.openapi_extra = {
            **(self.openapi_extra or {}),
            "x-auto-ontology-permissions": grant,
        }
        if permission != "public":
            browser: dict[str, list[str]] = {"browserSession": []}
            if method not in {"GET", "HEAD"}:
                browser["csrfToken"] = []
            security = [browser]
            if resource not in {"session", "user", "apiToken", "modelSettings"}:
                security.extend([{"apiKey": []}, {"bearerToken": []}])
            self.openapi_extra["security"] = security
        handler = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            await run_in_threadpool(authorize, request, permission)
            response = await handler(request)
            if authors.requested(key, request):
                return await run_in_threadpool(authors.decorate, key, response)
            return response

        return guarded


class SameOrigin:
    """Use ASGI directly so streaming responses and request bytes remain intact."""

    def __init__(self, app: ASGIApp, authority: str | None) -> None:
        self.app = app
        self.authority = authority

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host", "").lower()
        expected = self.authority or "testserver"
        # Bind to the actual listener. Browsers omit the default port.
        scheme = scope["scheme"]
        default_port = ":443" if scheme == "https" else ":80"
        authorities = {expected, expected.removesuffix(default_port)}
        origin = headers.get("origin")
        invalid = (
            host not in authorities
            or len(headers.getlist("host")) != 1
            or len(headers.getlist("origin")) > 1
            or (
                origin is not None
                and origin not in {f"{scheme}://{a}" for a in authorities}
            )
            or headers.get("sec-fetch-site") == "cross-site"
        )
        if invalid:
            await JSONResponse({"detail": "Invalid host or origin"}, 403)(
                scope, receive, send
            )
            return
        scope["headers"] = [
            (k, v)
            for k, v in scope["headers"]
            if not k.lower().startswith(
                (b"x-auto-ontology-", b"x-forwarded-", b"forwarded")
            )
        ]

        async def private(message: Message) -> None:
            if message["type"] == "http.response.start":
                response = MutableHeaders(scope=message)
                if scope["path"].startswith("/api/") or "cache-control" not in response:
                    response["cache-control"] = "private, no-store"
                response["x-content-type-options"] = "nosniff"
                response["referrer-policy"] = "no-referrer"
                response["x-frame-options"] = "DENY"
            await send(message)

        await self.app(scope, receive, private)


def install(app: FastAPI, authority: str | None) -> None:
    app.router.route_class = ProtectedRoute
    app.add_middleware(SameOrigin, authority=authority)
    app.state.throttle = LoginThrottle()
    generate = app.openapi

    def public_contract() -> dict[str, Any]:
        document = generate()
        # Several shared handler docstrings describe the private gateway.
        # The standalone contract must only advertise local credentials.
        descriptions = {
            (
                "/api/groups",
                "post",
            ): "Create a group and its members. Requires the caller's own admin role.",
            ("/api/tags", "post"): "Create a tag and record the authenticated author.",
            (
                "/api/tags/{tag_id}",
                "patch",
            ): "Rename a tag and record the authenticated editor.",
            (
                "/api/tags/{tag_id}/targets",
                "post",
            ): "Label an object the caller can edit.",
            (
                "/api/conversation-uploads",
                "post",
            ): "Upload a JSON transcript, index turns and queue its graph for the local worker.",
        }
        for (path, method), description in descriptions.items():
            document["paths"][path][method]["description"] = description
        for model in ("ConversationUpload", "Rule", "Tag", "TagItem"):
            schema = document["components"]["schemas"][model]
            schema["description"] = schema.get("description", "").split(".")[0] + "."
        for path in ("/api/tags", "/api/tags/{tag_id}"):
            operation = document["paths"][path]["get"]
            params = operation.setdefault("parameters", [])
            if not any(param["name"] == "authors" for param in params):
                params.append(
                    {
                        "name": "authors",
                        "in": "query",
                        "required": False,
                        "schema": {"type": "string", "enum": ["1"]},
                        "description": "Include author profiles for callers with tag:manage.",
                    }
                )
        document.setdefault("components", {})["securitySchemes"] = {
            "browserSession": {"type": "apiKey", "in": "cookie", "name": COOKIE},
            "csrfToken": {
                "type": "apiKey",
                "in": "header",
                "name": "X-CSRF-Token",
                "description": "Use csrf_token from sign-in or the session response for browser writes.",
            },
            "apiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
            "bearerToken": {
                "type": "http",
                "scheme": "bearer",
                "description": "Local API token",
            },
        }
        return document

    app.openapi = public_contract

    @app.exception_handler(_secrets.LockedSettings)
    @app.exception_handler(_secrets.SettingsChanged)
    def settings_problem(request: Request, exc: Exception) -> Response:
        return JSONResponse(
            {"detail": str(exc)},
            409 if isinstance(exc, _secrets.SettingsChanged) else 503,
        )

    @app.exception_handler(RequestValidationError)
    def invalid(request: Request, exc: RequestValidationError) -> Response:
        # Never echo fields containing passwords, connection secrets or raw files.
        return JSONResponse(
            {
                "detail": [
                    {"loc": e["loc"], "type": e["type"], "msg": "Invalid request field"}
                    for e in exc.errors()
                ]
            },
            422,
        )


def register(
    app: FastAPI,
    router: Any,
    *,
    route_class: type[ProtectedRoute] = ProtectedRoute,
    skip: set[str] | None = None,
) -> None:
    """Copy the HTTP contract, never the private server middleware or lifespan."""
    for route in router.routes:
        if not isinstance(route, APIRoute):
            raise RuntimeError(f"Unexpected nested route {route!r}")
        (method,) = route.methods
        if skip and f"{method} {route.path}" in skip:
            continue
        app.router.add_api_route(
            "/api" + route.path,
            route.endpoint,
            route_class_override=route_class,
            methods=route.methods,
            response_model=route.response_model,
            status_code=route.status_code,
            response_class=route.response_class,
            responses=route.responses,
            response_model_exclude_none=route.response_model_exclude_none,
            response_model_exclude_unset=route.response_model_exclude_unset,
            response_model_exclude_defaults=route.response_model_exclude_defaults,
            response_model_by_alias=route.response_model_by_alias,
            description=route.description,
            summary=route.summary,
            dependencies=route.dependencies,
            openapi_extra=route.openapi_extra,
            tags=route.tags or [route.path.split("/")[1]],
        )
