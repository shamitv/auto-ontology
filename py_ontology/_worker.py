# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run blocking source and model work in killable, private Python processes."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
import logging
import multiprocessing as mp
from multiprocessing.connection import Connection
import os
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING

from py_ontology import _runtime
from py_ontology.documentation.policy import Policy

if TYPE_CHECKING:
    from auto_ontology.connectors.base import SQLDatabase
    from py_ontology._sources import Source


@dataclass(frozen=True)
class Snapshot:
    directory: Path
    models: _runtime.Models
    sources: tuple[Source, ...]
    documentation: Policy = Policy()


def _guard_parent() -> None:
    parent = mp.parent_process()
    if parent:
        parent.join()
        # The listener died without draining us. Never survive the instance lock.
        os._exit(1)


@contextmanager
def bind(spec: Snapshot, *, allow_partial: bool = False) -> Iterator[list[SQLDatabase]]:
    from auto_ontology.dal.session import local_store
    from auto_ontology.vdb.runtime import configure
    from auto_ontology.connectors.registry import local_connectors

    with ExitStack() as scope:
        scope.enter_context(local_store(spec.directory / "ontology.sqlite3"))
        scope.enter_context(configure(spec.models.embedding))
        _runtime.install(spec.models, spec.sources)
        scope.callback(_runtime.install, _runtime.Models())
        sources = []
        for source in spec.sources:
            try:
                connector = scope.enter_context(closing(source.open()))
                # Most remote drivers only connect on their first request.
                # Check access on warmup, including after a clean restart.
                if allow_partial and (ping := getattr(connector, "ping", None)):
                    ping()
                sources.append(connector)
            except Exception:
                if not allow_partial:
                    raise
        if not sources:
            raise RuntimeError("No accessible sources")
        scope.enter_context(local_connectors(sources))
        yield sources


def isolate() -> None:
    # Third-party drivers and provider exceptions can include credentials.
    logging.disable(logging.CRITICAL)
    Thread(target=_guard_parent, daemon=True).start()


def pipeline(spec: Snapshot, stage: str, notify: Callable[[str], None]) -> None:
    from auto_ontology.ingestion_service import history
    from auto_ontology.ingestion_service.ingest import run_ingest
    from auto_ontology.ingestion_service.rules import replay_rules
    from auto_ontology.semantic.compile import run_semantic_compilation
    from auto_ontology.vdb import reindex

    with bind(spec) as sources:
        (source,) = sources
        name = source.database_name
        if stage == "ingestion":
            if source.dialect == "sqlite":
                from auto_ontology.semantic.local_relationships import (
                    register_new_source,
                )

                register_new_source(name)
            run_ingest(source)
            from auto_ontology.infra.feature_flags import is_flag_enabled

            if not is_flag_enabled("semantic_compilation_enabled"):
                replay_rules("ingestion")
                notify("paused")
                return
            notify("compilation")
            stage = "compilation"
        if stage == "compilation":
            run = history.record_run_start()
            try:
                run_semantic_compilation(name)
                replay_rules("semantic")
            except Exception:
                history.record_run_finish(run, history.RUN_FAILED)
                raise
            history.record_run_finish(run, history.RUN_SUCCEEDED)
            notify("indexing")
        if stage == "documentation":
            if spec.documentation.enabled and source.dialect == "sqlite":
                from py_ontology.documentation.pipeline import generate

                generate(source, spec.documentation)
            return
        # Publish completion to the coordinator first. Only a verified index
        # can release a separate documentation job or a query worker.
        reindex.rebuild(databases={name})


def run(spec: Snapshot, stage: str, output: Connection) -> None:
    isolate()
    from auto_ontology.semantic.local_relationships import RelationshipDiscoveryError

    with output:
        try:
            pipeline(spec, stage, output.send)
            output.send("complete")
        except RelationshipDiscoveryError:
            output.send("relationship discovery failed")
        except ImportError:
            output.send("driver unavailable")
        except Exception:
            output.send("failed")


def chat(requests: mp.Queue, events: mp.Queue, spec: Snapshot) -> None:
    isolate()
    from auto_ontology.server.chat.worker import _worker_loop, _TAG_ERROR

    try:
        with bind(spec, allow_partial=True):
            _worker_loop(requests, events)
    except Exception:
        events.put((_TAG_ERROR, "Cannot open the local worker settings"))
