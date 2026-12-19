# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Keep one warmed agent for a specific set of ready sources."""

from threading import Lock
from time import monotonic

from fastapi import HTTPException

from auto_ontology.server.chat.worker import PrewarmedWorker
from py_ontology._worker import Snapshot


class ChatPool:
    def __init__(self, spec: Snapshot) -> None:
        self.spec = spec
        self._lock = Lock()
        self._active: set[PrewarmedWorker] = set()
        self._idle: PrewarmedWorker | None = None
        self._warming: PrewarmedWorker | None = None
        self._closed = False
        self.failed = False
        self._started = 0.0
        self.available: set[str] = set()

    def poll(self) -> None:
        """Poll the ready handshake off the event loop, without waiting for imports."""
        with self._lock:
            if self._closed or self.failed:
                return
            if self._idle is not None:
                if self._idle.is_alive():
                    return
                self._idle = None
            if self._active:
                return
            if not self._warming:
                self.available.clear()
                self._warming = PrewarmedWorker(snapshot=self.spec)
                self._started = monotonic()
            worker = self._warming
            if worker.drain_until_ready(timeout=0.001):
                self._idle, self._warming = worker, None
                self.available = set(worker.ready_sources)
            elif worker.startup_error or monotonic() - self._started > 90:
                worker.kill()
                self._warming = None
                self.failed = True

    def acquire(self) -> PrewarmedWorker:
        with self._lock:
            if self._closed or not self.available:
                raise HTTPException(503, "Chat worker is starting")
            worker, self._idle = self._idle, None
            if worker is None or not worker.is_alive():
                worker = PrewarmedWorker(snapshot=self.spec)
            self._active.add(worker)
            return worker

    def return_alive(self, worker: PrewarmedWorker) -> None:
        with self._lock:
            self._active.discard(worker)
            if not self._closed and self._idle is None and worker.is_alive():
                self._idle = worker
                return
            worker.kill()

    def replace(self, worker: PrewarmedWorker) -> None:
        with self._lock:
            self._active.discard(worker)
            worker.kill()

    def shutdown(self, *, drain: bool = False) -> None:
        with self._lock:
            self._closed = True
            self.available.clear()
            for worker in (self._idle, self._warming):
                if worker:
                    worker.kill()
            if not drain:
                for worker in self._active:
                    worker.kill()
                self._active.clear()

    def busy(self) -> bool:
        with self._lock:
            return bool(self._active)
