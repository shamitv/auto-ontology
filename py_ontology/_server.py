# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Development listener. The legacy backend trusts a private gateway and must stay separate."""

from __future__ import annotations

import asyncio
import errno
import json
import socket
import sys
from importlib.resources import files
from typing import Any

import uvicorn
from fastapi import FastAPI, Response
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError

from auto_ontology.dal.schema_version import schema_state
from py_ontology import __version__
from py_ontology._instance import instance_lock
from py_ontology._storage import open_storage
from py_ontology.config import Settings, load_settings
from py_ontology.service import QUERY_UNAVAILABLE


def create_app(
    authority: str | None = None,
    source_urls: tuple[str, ...] = (),
    *,
    settings: Settings | None = None,
) -> FastAPI:
    """Keep the development API independent of model and source clients."""
    from py_ontology.web import (
        catalog,
        history,
        management,
        models,
        security,
        settings as web_settings,
        signin,
        sources,
    )

    app = FastAPI(
        title="Py-Ontology",
        version=__version__,
        openapi_url=None,
        redirect_slashes=False,
    )
    security.install(app, authority)
    security.register(app, signin.router)
    security.register(app, management.router)
    app.state.settings = settings or load_settings(environ={})
    security.register(app, models.router)
    security.register(app, web_settings.router)
    security.register(app, history.router)
    app.state.source_labels = sources.labels(source_urls)
    security.register(app, sources.router)
    catalog.mount(app)
    page = (files("py_ontology") / "static" / "index.html").read_text(encoding="utf-8")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index() -> str:
        return page.replace("{{version}}", __version__)

    @app.get("/api/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/health")
    def health(response: Response) -> dict[str, str | bool]:
        if not schema_state().current:
            response.status_code = 503
            return {
                "status": "degraded",
                "queryable": False,
                "detail": "SQLite schema unavailable",
            }
        return {
            "status": "ok",
            "version": __version__,
            "queryable": False,
            "detail": QUERY_UNAVAILABLE,
        }

    @app.get("/api/version")
    def version() -> dict[str, str]:
        return {"version": __version__}

    return app


def _send(channel: socket.socket, **message: Any) -> None:
    channel.sendall(json.dumps(message).encode() + b"\n")


class _Server(uvicorn.Server):
    """Report readiness only after Uvicorn has started the listener."""

    def __init__(
        self, config: uvicorn.Config, control: socket.socket, port: int
    ) -> None:
        super().__init__(config)
        self.control = control
        self.port = port

    async def main_loop(self) -> None:
        loop = asyncio.get_running_loop()

        def parent_closed() -> None:
            # EOF also handles a parent killed without a chance to call stop().
            loop.remove_reader(self.control)
            self.should_exit = True

        loop.add_reader(self.control, parent_closed)
        try:
            _send(self.control, port=self.port)
            await super().main_loop()
        finally:
            loop.remove_reader(self.control)


def main(control: socket.socket) -> int:
    with control.makefile("rb") as reader:
        payload = reader.readline()
    if not payload:
        return 1
    config = json.loads(payload)
    managed = config.pop("managed")
    for name in (
        "sources",
        "reasoning",
        "non_reasoning",
        "embedding",
        "rerank",
        "rerank_enabled",
    ):
        if name not in managed:
            config.pop(name, None)
    settings = load_settings(environ={}, **config)
    family = socket.AF_INET6 if ":" in settings.host else socket.AF_INET
    try:
        with (
            instance_lock(settings.data_dir),
            socket.create_server(
                (settings.host, settings.port), family=family
            ) as listener,
            open_storage(settings.data_dir, settings.embedding),
        ):
            from py_ontology.web.accounts import bootstrap

            if not bootstrap(settings.admin_email, settings.admin_password):
                _send(control, bootstrap_required=True)
                return 1
            host = f"[{settings.host}]" if family == socket.AF_INET6 else settings.host
            config = uvicorn.Config(
                create_app(
                    f"{host}:{listener.getsockname()[1]}",
                    settings.sources,
                    settings=settings,
                ),
                log_level=settings.log_level.lower(),
                access_log=False,
                proxy_headers=False,
                timeout_graceful_shutdown=3,
            )
            _Server(config, control, listener.getsockname()[1]).run(sockets=[listener])
    except (OSError, RuntimeError, ValueError, SQLAlchemyError) as error:
        message = (
            "SQLite storage unavailable. Check directory permissions and restore a verified backup if needed."
            if isinstance(error, SQLAlchemyError)
            else str(error)
        )
        if isinstance(error, OSError) and error.errno == errno.EADDRINUSE:
            message = f"Port {settings.port} is already in use"
        try:
            _send(control, error=message)
        except OSError:
            pass  # The parent cancelled startup.
        return 1
    return 0


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as channel:
        raise SystemExit(main(channel))
