# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Development listener. The legacy backend trusts a private gateway and must stay separate."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
import errno
import json
import logging
import socket
import sys
from typing import Any

import uvicorn
from fastapi import FastAPI, Response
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
    workers: bool = False,
) -> FastAPI:
    """Start workers only in the process holding the instance lock."""
    from py_ontology.web import (
        catalog,
        concepts,
        documentation,
        history,
        management,
        models,
        relationship_reviews,
        security,
        settings as web_settings,
        signin,
        sources,
    )

    config = settings or load_settings(environ={})

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not workers:
            yield
            return
        from py_ontology._jobs import Coordinator
        from auto_ontology.ingestion_service.conversation_graph_scheduler import (
            ConversationGraphScheduler,
        )
        from auto_ontology.ingestion_service.profiling_jobs import ProfilingDispatcher

        jobs = Coordinator(replace(config, admin_email=None, admin_password=None))
        app.state.coordinator = jobs

        class LocalGraphs(ConversationGraphScheduler):
            async def _run_once(self) -> None:
                if not jobs.models.missing:
                    await super()._run_once()

        graphs = LocalGraphs()
        loop = asyncio.get_running_loop()
        app.state.trigger_graph = lambda: loop.call_soon_threadsafe(graphs.trigger)
        profiles = ProfilingDispatcher()
        await asyncio.to_thread(jobs.load)
        jobs.start()
        graphs.start()
        profiles.start()
        try:
            yield
        finally:
            await jobs.stop()
            await graphs.stop()
            await profiles.stop()
            await asyncio.to_thread(jobs.close)

    app = FastAPI(
        lifespan=lifespan,
        title="Py-Ontology",
        version=__version__,
        openapi_url=None,
        redirect_slashes=False,
    )
    security.install(app, authority)
    security.register(app, signin.router)
    security.register(app, management.router)
    app.state.source_labels = sources.labels(source_urls or config.sources)
    app.state.settings = replace(
        config,
        admin_email=None,
        admin_password=None,
        sources=tuple(app.state.source_labels),
    )
    security.register(app, models.router)
    security.register(app, web_settings.router)
    security.register(app, history.router)
    security.register(app, sources.router)
    security.register(app, relationship_reviews.router)
    security.register(app, documentation.router)
    security.register(app, concepts.router)
    catalog.mount(app)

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
        coordinator = getattr(app.state, "coordinator", None)
        ready = bool(coordinator and coordinator.status()["queryable"])
        return {
            "status": "ok",
            "version": __version__,
            "queryable": ready,
            "detail": "Ready" if ready else QUERY_UNAVAILABLE,
        }

    @app.get("/api/version")
    def version() -> dict[str, str]:
        return {"version": __version__}

    from py_ontology.web import ui

    ui.mount(app)
    return app


def _message(**fields: Any) -> bytes:
    return json.dumps(fields).encode() + b"\n"


class _Server(uvicorn.Server):
    """Report readiness only after Uvicorn has started the listener."""

    def __init__(
        self, config: uvicorn.Config, control: socket.socket, port: int
    ) -> None:
        super().__init__(config)
        self.control = control
        self.port = port

    async def _watch_owner(self) -> None:
        # Socket coroutines also work on Windows' ProactorEventLoop, where
        # add_reader is unavailable. Keep diagnostics on the private channel.
        loop = asyncio.get_running_loop()
        try:
            while await loop.sock_recv(self.control, 1) == b"?":
                status = self.config.app.state.coordinator.readiness()
                await loop.sock_sendall(self.control, _message(**status))
        except OSError:
            pass
        finally:
            # EOF also handles a parent killed without a chance to call stop().
            self.should_exit = True

    async def main_loop(self) -> None:
        self.control.sendall(_message(port=self.port))
        self.control.setblocking(False)
        watch = asyncio.create_task(self._watch_owner())
        try:
            await super().main_loop()
        finally:
            watch.cancel()
            with suppress(asyncio.CancelledError):
                await watch


def main(control: socket.socket) -> int:
    # This dedicated interpreter also runs chart, coverage and graph calls.
    # Provider exceptions may echo credentials or request data in tracebacks.
    # Keep the listener's own lifecycle and job diagnostics available.
    for name in ("llm_invoke", "embedding", "rerank", "retriever"):
        logging.getLogger("auto_ontology.utils." + name).disabled = True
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
        "reviewer",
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
            from py_ontology.web.ui import browser_assets

            browser_assets()

            if not bootstrap(settings.admin_email, settings.admin_password):
                control.sendall(_message(bootstrap_required=True))
                return 1
            host = f"[{settings.host}]" if family == socket.AF_INET6 else settings.host
            config = uvicorn.Config(
                create_app(
                    f"{host}:{listener.getsockname()[1]}",
                    settings=settings,
                    workers=True,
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
        if isinstance(error, OSError) and error.errno in (
            errno.EADDRINUSE,
            getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE),
        ):
            message = f"Port {settings.port} is already in use"
        try:
            control.sendall(_message(error=message))
        except OSError:
            pass  # The parent cancelled startup.
        return 1
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        channel = socket.fromshare(sys.stdin.buffer.read())
        channel.set_inheritable(False)
    else:
        channel = socket.socket(fileno=int(sys.argv[1]))
    with channel:
        raise SystemExit(main(channel))
