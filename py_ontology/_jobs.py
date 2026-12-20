# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""One local scheduler. Only the instance owner may publish worker progress."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256
import json
import multiprocessing as mp
from multiprocessing.connection import Connection
from threading import RLock
from time import monotonic, time
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import select

from auto_ontology.dal import connections
from auto_ontology.dal.application import configurations as config
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.infra.feature_flags import is_flag_enabled
from auto_ontology.ingestion_service.scheduler import IntervalScheduler
from auto_ontology.vdb import DATA_VDB_COLLECTION, SEMANTIC_VDB_COLLECTION, reindex
from auto_ontology.vdb.schema import generations
from py_ontology import _runtime, _secrets, _worker
from py_ontology._pool import ChatPool
from py_ontology._sources import Source
from py_ontology.config import Settings
from py_ontology.documentation import policy
from py_ontology.web.settings import save

PREFIX = "source_job:"
REFRESH = timedelta(days=1).total_seconds()
REQUIRED = {DATA_VDB_COLLECTION, SEMANTIC_VDB_COLLECTION}


@dataclass
class Job:
    source: Source
    identity: str
    stage: str = "ingestion"
    error: str = ""
    process: mp.Process | None = None
    pipe: Connection | None = None
    started: float = 0
    completed: float = 0
    resume: str = "complete"
    last_documented: str = ""
    documentation_error: str = ""

    @property
    def indexed(self) -> bool:
        return self.stage in {"complete", "documentation"} and not self.error

    def checkpoint(self) -> None:
        save(
            PREFIX + self.source.name,
            json.dumps(
                dict(
                    identity=self.identity,
                    stage=self.stage,
                    completed=self.completed,
                    resume=self.resume,
                    indexed_before_draft=True,
                    documentation_error=self.documentation_error,
                    last_documented=self.last_documented,
                )
            ),
        )

    def launch(self, spec: _worker.Snapshot) -> None:
        ctx = mp.get_context("spawn")
        reader, writer = ctx.Pipe(duplex=False)
        proc = ctx.Process(
            target=_worker.run, args=(spec, self.stage, writer), daemon=True
        )
        with writer:
            proc.start()
        self.process = proc
        self.pipe = reader
        self.started = monotonic()

    def stop(self) -> None:
        if self.process:
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(0.5)
            if self.process.is_alive():
                self.process.kill()
            self.process.join()
            self.process.close()
            self.process = None
        if self.pipe:
            self.pipe.close()
            self.pipe = None

    def poll(self) -> None:
        if not self.pipe or not self.process:
            return
        while self.pipe.poll():
            try:
                update = self.pipe.recv()
            except EOFError:
                break
            if update in {
                "failed",
                "driver unavailable",
                "relationship discovery failed",
            }:
                self.error = self.stage + " failed" if update == "failed" else update
                self.stop()
                return
            if update == "paused":
                self.stage = "compilation"
                self.checkpoint()
                self.stop()
                return
            if update == "indexing":
                # Only a freshly compiled catalog emits this transition. A
                # standalone vector repair keeps its own resume checkpoint.
                self.documentation_error = ""
                if policy.read(self.source.name, self.identity).enabled:
                    self.resume = "documentation"
            self.stage = update
            self.started = monotonic()
            if update == "complete":
                self.stop()
                self.stage, self.resume = self.resume, "complete"
                if self.stage == "complete":
                    self.completed = time()
                self.checkpoint()
                return
            self.checkpoint()
        if not self.process.is_alive():
            self.error = self.stage + " failed"
            self.stop()
        elif monotonic() - self.started > (900 if self.stage == "ingestion" else 7200):
            self.error = self.stage + " timed out"
            self.stop()


class Coordinator(IntervalScheduler):
    """Drive independent source jobs and a chat pool for the current revision."""

    name = "local sources"

    def __init__(self, settings: Settings) -> None:
        super().__init__(timedelta(seconds=0.4))
        self._settings = settings
        self._lock = RLock()
        self.jobs: dict[str, Job] = {}
        self.invalid: dict[str, str] = {}
        self.models = _runtime.Models()
        self._validated: _runtime.Models | None = None
        self._probe_error = ""
        self._reviewer_error = ""
        self._dimensions: int | None = None
        self.missing: list[str] = []
        self.compile_enabled = False
        self.pool: ChatPool | None = None
        self._next_pool: ChatPool | None = None
        self._draining: list[ChatPool] = []

    def _sources(self) -> Iterator[Source]:
        if "sources" in self._settings.managed:
            for index, url in enumerate(self._settings.sources):
                try:
                    yield Source.startup(url)
                except ValueError:
                    self.invalid[f"Source {index + 1}"] = "configuration failed"
            return
        for row in connections.list_connections():
            name = row["database"]
            try:
                _, data = _secrets.read("source:" + name)
                yield Source.saved(data)
            except (ValueError, KeyError, _secrets.LockedSettings):
                self.invalid[name] = "configuration failed"

    def load(self) -> None:
        """Read committed settings. Reconcile checkpoints before accepting queries."""
        self.invalid = {}
        self._probe_error = ""
        try:
            self.models = _runtime.Models.resolve(self._settings)
            self.missing = self.models.missing
        except _secrets.LockedSettings:
            self.models = _runtime.Models()
            self.missing = ["settings key"]
        self.compile_enabled = is_flag_enabled("semantic_compilation_enabled")
        inputs = list(self._sources())
        if not inputs and not self.invalid:
            self.missing.append("source")
        values = {
            r["key"]: r["value"]
            for r in store().query_read(select(config.c.key, config.c.value))
        }
        jobs = {}
        seen: dict[str, str] = {}
        for source in inputs:
            name = source.name
            other = seen.setdefault(name.casefold(), name)
            if other in jobs or other in self.invalid:
                jobs.pop(other, None)
                self.invalid[other] = self.invalid[name] = "duplicate source name"
                continue
            # Never persist the connection URL, credentials or model keys.
            identity = sha256(
                json.dumps(
                    [
                        source.url,
                        source.options,
                        [
                            (e.endpoint, e.model) if e else None
                            for e in (self.models.reasoning, self.models.non_reasoning)
                        ],
                    ],
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            job = jobs[name] = Job(source, identity)
            record = json.loads(values.get(PREFIX + name, "{}"))
            if record.get("identity") == identity:
                job.stage = record["stage"]
                job.completed = record["completed"]
                job.resume = record.get("resume", "complete")
                job.last_documented = record.get("last_documented", "")
                job.documentation_error = record.get("documentation_error", "")
                if job.stage == "documentation" and not record.get(
                    "indexed_before_draft"
                ):
                    job.stage, job.resume = "indexing", "documentation"
            key = "pending_ingest:" + name
            managed = "sources" in self._settings.managed
            enrollment = policy.PENDING + name
            if source.url.startswith("sqlite://"):
                with write_transaction():
                    policy.enroll(
                        name,
                        identity,
                        new=not record if managed else enrollment in values,
                        examples=self._settings.documentation_examples
                        if managed
                        else json.loads(values.get(enrollment, "false")),
                    )
                    if enrollment in values:
                        store().query_write(
                            config.delete().where(config.c.key == enrollment)
                        )
            if key in values and not managed:
                job.stage = "ingestion"
                job.resume = "complete"
                with write_transaction():
                    job.checkpoint()
                    store().query_write(config.delete().where(config.c.key == key))
            if job.stage == "complete" and time() - job.completed >= REFRESH:
                job.stage = "ingestion"
            if job.indexed and "pending_semantic_compile" in values:
                job.stage = "compilation"
                job.checkpoint()
            self._check_index(job)
        if jobs and "pending_semantic_compile" in values:
            store().query_write(
                config.delete().where(config.c.key == "pending_semantic_compile")
            )
        self.jobs = jobs
        _runtime.install(self.models, tuple(job.source for job in jobs.values()))

    def _check_index(self, job: Job) -> None:
        if job.stage == "indexing":
            return
        entries = reindex.status({job.source.name})
        mismatch = self._validated == self.models and store().query_read(
            select(generations.c.id)
            .where(
                generations.c.database_name == job.source.name,
                generations.c.active,
                generations.c.dimensions != self._dimensions,
            )
            .limit(1)
        )
        if mismatch or any(e.state != "ready" for e in entries):
            job.error = "reindex required"
        elif job.indexed and not REQUIRED.issubset(
            {e.collection for e in entries if e.completed}
        ):
            job.error = "index incomplete"

    def _clear_pool(self) -> None:
        _runtime.publish_ready(set())
        if self._next_pool:
            self._next_pool.shutdown()
            self._next_pool = None
        if self.pool:
            self.pool.shutdown()
            self.pool = None
        for pool in self._draining:
            pool.shutdown()
        self._draining.clear()

    def close(self) -> None:
        with self._lock:
            self._clear_pool()
            for job in self.jobs.values():
                job.stop()
            _runtime.install(_runtime.Models())

    @contextmanager
    def change(self, *, reviewer_only: bool = False) -> Iterator[None]:
        # Stop writers *before* reset/delete, outside any SQLite transaction.
        # A stale process can neither recreate rows nor mark a newer job ready.
        with self._lock:
            if reviewer_only:
                # Save has already probed the override. Drain in-flight chats and
                # issue the new snapshot only to future chats. No writer uses it.
                yield
                self._refresh_chat(())
                models = _runtime.Models.resolve(self._settings)
                if self._validated == self.models:
                    self._validated = models
                self._reviewer_error = ""
                self.models = models
                _runtime.install(models, tuple(j.source for j in self.jobs.values()))
                return
            self.close()
            try:
                yield
            finally:
                self.load()

    def dictionary_sources(self) -> list[dict[str, Any]]:
        with self._lock:
            result = []
            for name, job in self.jobs.items():
                if job.source.url.startswith("sqlite://"):
                    setting = policy.read(name, job.identity)
                    result.append(
                        dict(
                            name=name,
                            enabled=setting.enabled,
                            include_examples=setting.include_examples,
                            state="documentation"
                            if job.stage == "documentation" and not job.error
                            else self._state(job),
                            query_state=self._state(job),
                            documentation_error=job.documentation_error,
                            last_documented=job.last_documented,
                            progress=policy.progress(name),
                        )
                    )
            return result

    @contextmanager
    def dictionary_edit(self, name: str) -> Iterator[None]:
        # Prevent a concurrent refresh/reconfiguration between a decision and reindex.
        with self._lock:
            job = self.jobs.get(name)
            if not job or not job.source.url.startswith("sqlite://"):
                raise HTTPException(404, "Unknown SQLite source")
            if job.process or job.stage != "complete" or job.error or self.missing:
                raise HTTPException(409, "Wait for the source to become ready")
            yield

    def document(self, name: str, *, enabled: bool, include_examples: bool) -> None:
        with self._lock:
            job = self.jobs.get(name)
            if not job or not job.source.url.startswith("sqlite://"):
                raise HTTPException(404, "Unknown SQLite source")
            if not enabled:
                # A cancellation only interrupts documentation, never ingestion.
                if job.stage == "documentation":
                    job.stop()
                    job.stage = "complete"
                    job.completed = time()
                if job.resume == "documentation":
                    job.resume = "complete"
            else:
                if job.process or job.stage != "complete" or job.error or self.missing:
                    raise HTTPException(409, "Wait for the source to become ready")
                if (
                    not self.compile_enabled
                    or not is_flag_enabled("description_generation_enabled")
                    or not is_flag_enabled("data_profiling_enabled")
                ):
                    raise HTTPException(
                        409, "Enable compilation, data profiling and descriptions first"
                    )
                job.stage = "documentation"
            job.documentation_error = ""
            with write_transaction():
                policy.configure(
                    name,
                    job.identity,
                    enabled=enabled,
                    include_examples=include_examples,
                )
                job.checkpoint()

    def enqueue(self, database: str | None, *, rebuild: bool) -> None:
        with self._lock:
            if database is not None and database not in self.jobs:
                raise HTTPException(404, "Unknown source")
            if self.missing:
                raise HTTPException(409, "Complete setup first")
            targets = [
                j for n, j in self.jobs.items() if database is None or database == n
            ]
            if not targets or any(j.process for j in targets):
                raise HTTPException(409, "No idle source selected")
            if rebuild and any(j.source.name not in reindex.sources() for j in targets):
                raise HTTPException(409, "Ingest the source first")
            if self._probe_error and not rebuild:
                self._probe_error = ""
                return
            if (
                self._reviewer_error
                and not rebuild
                and all(j.stage == "complete" and not j.error for j in targets)
            ):
                self._validated = None
                return
            if self.pool and any(j.source in self.pool.spec.sources for j in targets):
                self._clear_pool()
            for job in targets:
                if rebuild:
                    # Repairing stale vectors must not bypass a paused or failed stage.
                    if job.stage != "indexing":
                        job.resume = job.stage
                    job.stage = "indexing"
                elif job.stage == "complete":
                    job.stage = "ingestion"
                job.error = ""
                job.checkpoint()

    async def _run_once(self) -> None:
        await asyncio.to_thread(self._advance)

    def _validate(self) -> bool:
        # No connection attempt with an incomplete setup. Probe once per
        # revision, outside the lock, before sending any source data.
        from py_ontology.web.models import _probe

        with self._lock:
            if (
                not self.jobs
                or self.missing
                or self._stop.is_set()
                or self._probe_error
            ):
                return False
            models = self.models
            if self._validated == models:
                return True
        dimensions = None
        reviewer_error = ""
        for role in ("reasoning", "non_reasoning", "embedding", "rerank", "reviewer"):
            endpoint = getattr(models, role)
            if (
                endpoint is None
                or role == "non_reasoning"
                and endpoint == models.reasoning
            ):
                continue
            try:
                result = _probe(role, endpoint)
            except Exception:
                if role == "reviewer":
                    # A broken reviewer blocks chat, never source processing.
                    reviewer_error = "reviewer probe failed"
                    continue
                with self._lock:
                    if models == self.models:
                        self._probe_error = role + " probe failed"
                return False
            if role == "embedding":
                dimensions = result.dimensions
        with self._lock:
            if models != self.models:
                return False
            self._dimensions = dimensions
            self._reviewer_error = reviewer_error
            self._validated = models
            for job in self.jobs.values():
                self._check_index(job)
            return True

    def _advance(self) -> None:
        if not self._validate():
            return
        with self._lock:
            if self.models != self._validated:
                return
            if self.missing or self._stop.is_set():
                return
            for job in self.jobs.values():
                if job.process:
                    drafting = job.stage == "documentation"
                    job.poll()
                    if drafting and not job.process and not job.error:
                        result = policy.progress(job.source.name)
                        if result.get("status") == "complete":
                            job.last_documented = result["finished_at"].isoformat()
                        elif not result:
                            job.documentation_error = (
                                "No current evidence. Refresh the connection."
                            )
                        job.checkpoint()
                    if drafting and job.error:
                        job.documentation_error, job.error = job.error, ""
                        job.stage = "complete"
                        job.completed = time()
                        job.checkpoint()
                    if not job.process and not job.error:
                        self._check_index(job)
                if (
                    job.stage == "complete"
                    and not job.error
                    and time() - job.completed >= REFRESH
                ):
                    job.stage = "ingestion"
                    job.checkpoint()
            slots = 2 - sum(j.process is not None for j in self.jobs.values())
            for job in self.jobs.values():
                if not slots:
                    break
                if job.stage == "complete" or job.error or job.process:
                    continue
                if job.stage == "compilation" and not self.compile_enabled:
                    continue
                job.launch(
                    _worker.Snapshot(
                        self._settings.data_dir,
                        replace(self.models, reviewer=None),
                        (job.source,),
                        policy.read(job.source.name, job.identity),
                    )
                )
                slots -= 1
            ready = tuple(j.source for j in self.jobs.values() if j.indexed)
            self._draining = [p for p in self._draining if p.busy()]
            self._refresh_chat(() if self._reviewer_error else ready)
            _runtime.publish_ready(self.pool.available if self.pool else set())

    def _refresh_chat(self, ready: tuple[Source, ...]) -> None:
        # Keep answering on the previous set while additional sources warm up.
        # A removed source, in contrast, must stop taking new questions now.
        if self._next_pool and self._next_pool.spec.sources != ready:
            self._next_pool.shutdown()
            self._next_pool = None
        if self.pool and any(s not in ready for s in self.pool.spec.sources):
            self.pool.shutdown(drain=True)
            self._draining.append(self.pool)
            self.pool = None
        if not ready:
            return
        if self.pool:
            self.pool.poll()
            if self.pool.spec.sources == ready:
                return
        if not self._next_pool:
            self._next_pool = ChatPool(
                _worker.Snapshot(self._settings.data_dir, self.models, ready)
            )
        self._next_pool.poll()
        if self._next_pool.available or not self.pool or not self.pool.available:
            if self.pool:
                self.pool.shutdown(drain=True)
                self._draining.append(self.pool)
            self.pool, self._next_pool = self._next_pool, None

    def _state(self, job: Job) -> str:
        if self._probe_error:
            return self._probe_error
        if not self.missing and self.models != self._validated:
            return "pending model checks"
        if job.error:
            return job.error
        if job.process and not job.indexed:
            return job.stage
        if job.indexed:
            if self._reviewer_error:
                return self._reviewer_error
            if self.pool and job.source not in self.pool.spec.sources:
                if self._next_pool and self._next_pool.failed:
                    return "worker failed"
                return "starting chat"
            if self.pool and self.pool.failed:
                return "worker failed"
            if self.pool and self.pool.available:
                return (
                    "ready"
                    if job.source.name in self.pool.available
                    else "connection failed"
                )
            return "starting chat"
        if job.stage == "compilation" and not self.compile_enabled:
            return "paused"
        return "pending " + job.stage

    def status(self) -> dict[str, Any]:
        with self._lock:
            states = self.invalid | {
                name: self._state(j) for name, j in self.jobs.items()
            }
            ready = "ready" in states.values()
            active = any(j.process for j in self.jobs.values())
            return dict(
                sources=states,
                missing=self.missing,
                queryable=ready,
                worker_available=ready,
                calculated=any(j.indexed for j in self.jobs.values()),
                running=active,
                compilation="paused"
                if not self.compile_enabled
                else "running"
                if any(j.process and not j.indexed for j in self.jobs.values())
                else "compiled"
                if ready
                else "pending",
            )

    def readiness(self) -> dict[str, Any]:
        # The control socket is polled from Uvicorn's event loop. A settings
        # change may be waiting for child processes to exit under this lock.
        if not self._lock.acquire(blocking=False):
            return {"waiting": "source status update"}
        try:
            status = self.status()
        finally:
            self._lock.release()
        if status["queryable"]:
            return {"ready": True}
        if status["missing"]:
            return {"error": "Missing " + ", ".join(status["missing"])}
        states = status["sources"]
        detail = ", ".join(f"{name}: {state}" for name, state in states.items())
        waiting = any(
            s.startswith("pending")
            or s
            in {
                "ingestion",
                "compilation",
                "documentation",
                "indexing",
                "starting chat",
            }
            for s in states.values()
        )
        return {"waiting" if waiting else "error": detail}

    def chat(self, target: str | None) -> ChatPool:
        with self._lock:
            states = self.status()["sources"]
            if target and states.get(target) != "ready":
                raise HTTPException(
                    409, f"{target}: {states.get(target, 'unavailable')}"
                )
            if not self.pool or not self.pool.available:
                raise HTTPException(409, "No source is ready")
            return self.pool


@contextmanager
def changing(request: Request, *, reviewer_only: bool = False) -> Iterator[None]:
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is None:
        yield
    else:
        with coordinator.change(reviewer_only=reviewer_only):
            yield
