# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Python ownership of a single local Py-Ontology process."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from threading import Lock
from time import monotonic, sleep
from dataclasses import asdict
from pathlib import Path
from types import TracebackType
from typing import Self, Unpack

from py_ontology.config import ServiceOptions, load_settings

_START_TIMEOUT = 30.0
_STOP_TIMEOUT = 5.0
QUERY_UNAVAILABLE = "Querying is unavailable. Check setup and source status."


class BootstrapRequired(RuntimeError):
    """Only the instance owner can provision a fresh installation."""


class OntologyService:
    """Run the same loopback service as the CLI, using the current interpreter.

    Pass config= for an explicit TOML file. Keyword arguments override the
    environment and TOML. Port zero requests a free port from the OS.
    """

    def __init__(self, **options: Unpack[ServiceOptions]) -> None:
        self.settings = load_settings(**options)
        self._process: subprocess.Popen[bytes] | None = None
        self._control: socket.socket | None = None
        self._url: str | None = None
        self._readiness_lock = Lock()

    @property
    def url(self) -> str:
        if self._url is None:
            raise RuntimeError("The service has not started")
        self._check_running()
        return self._url

    def _check_running(self) -> subprocess.Popen[bytes]:
        process = self._process
        if process is None:
            raise RuntimeError("The service is stopped")
        if process.poll() is not None:
            raise RuntimeError(
                f"Service exited unexpectedly (status {process.returncode})"
            )
        return process

    def start(self) -> Self:
        """Wait for the child to own its instance lock and accept HTTP requests."""
        if self._process is not None:
            self._check_running()
            return self

        # Do not inherit unrelated application secrets, PYTHONPATH or .env.
        # Pin imports to the same installed distribution as this caller.
        env = {
            k: os.environ[k]
            for k in ("PATH", "HOME", "LANG", "LC_ALL")
            if k in os.environ
        }
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        control, child = socket.socketpair()
        self._control = control
        try:
            with child:
                self._process = subprocess.Popen(
                    [
                        sys.executable,
                        "-P",
                        "-m",
                        "py_ontology._server",
                        str(child.fileno()),
                    ],
                    pass_fds=(child.fileno(),),
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    env=env,
                )
            control.settimeout(_START_TIMEOUT)
            payload = asdict(self.settings)
            payload["data_dir"] = str(self.settings.data_dir)
            control.sendall(json.dumps(payload).encode() + b"\n")
            with control.makefile("rb") as stream:
                response = stream.readline()
            if not response:
                raise RuntimeError("Service exited before reporting readiness")
            result = json.loads(response)
            if result.get("bootstrap_required"):
                raise BootstrapRequired(
                    "First start requires AUTO_ONTOLOGY_ADMIN_EMAIL and AUTO_ONTOLOGY_ADMIN_PASSWORD or matching configuration settings"
                )
            if "error" in result:
                raise RuntimeError(result["error"])
            host = self.settings.host
            if ":" in host:
                host = f"[{host}]"
            self._url = f"http://{host}:{result['port']}"
            self._check_running()
            return self
        except BaseException:
            self.stop()
            raise

    def wait_until_queryable(self, timeout: float | None = None) -> None:
        """Wait for one usable source. Keep private failure details off the public API."""
        deadline = None if timeout is None else monotonic() + timeout
        while True:
            self._check_running()
            with self._readiness_lock:
                channel = self._control
                if channel is None:
                    raise RuntimeError("Service stopped")
                try:
                    channel.sendall(b"?")
                    with channel.makefile("rb") as reader:
                        reply = reader.readline()
                except OSError:
                    raise RuntimeError("Readiness channel closed") from None
            if not reply:
                raise RuntimeError("Service stopped while waiting for readiness")
            result = json.loads(reply)
            if result.get("ready"):
                return
            if "error" in result:
                raise RuntimeError("Querying is unavailable. " + result["error"])
            wait = 0.25
            if deadline is not None:
                wait = min(wait, deadline - monotonic())
                if wait <= 0:
                    raise TimeoutError("Waiting for " + result["waiting"])
            sleep(wait)

    def wait(self) -> None:
        """Block until stop, treating an unsolicited child exit as a failure."""
        process = self._check_running()
        code = process.wait()
        if self._process is process:
            self.stop()
            raise RuntimeError(f"Service exited unexpectedly (status {code})")

    def stop(self) -> None:
        """Close the control socket and reap the child, even after partial startup."""
        process, self._process = self._process, None
        self._url = None
        if self._control is not None:
            self._control.close()
            self._control = None
        if process is not None:
            try:
                process.wait(timeout=_STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            self.stop()
        except Exception as cleanup_error:
            if exc is None:
                raise
            exc.add_note(f"Service cleanup failed: {cleanup_error}")
