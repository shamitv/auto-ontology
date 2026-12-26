# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise actual subprocess ownership and HTTP readiness over loopback."""

import json
import os
import socket
import sqlite3
from contextlib import closing
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

import pytest

from py_ontology import ModelEndpoint, OntologyService, __version__

_opener = build_opener(ProxyHandler({}))


def _read(url: str) -> bytes:
    with _opener.open(url, timeout=5) as response:
        return response.read()


@pytest.fixture(autouse=True)
def owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTO_ONTOLOGY_ADMIN_EMAIL", "owner@example.org")
    monkeypatch.setenv("AUTO_ONTOLOGY_ADMIN_PASSWORD", "private-password")


def test_service_owns_listener_and_keeps_secrets_private(tmp_path, monkeypatch):
    directory = tmp_path / "instance"
    monkeypatch.setenv("AUTO_ONTOLOGY_ADMIN_PASSWORD", "private-password")
    before = dict(os.environ)
    service = OntologyService(
        data_dir=directory,
        port=0,
        reasoning=ModelEndpoint("https://example.org/v1", "test", "private-key"),
        sources=["postgresql://example:private-source@localhost/example"],
    )
    with patch("subprocess.Popen", wraps=subprocess.Popen) as spawn, service:
        assert service.start() is service
        spawn.assert_called_once()
        for secret in ("private-password", "private-key", "private-source"):
            assert secret not in repr(spawn.call_args)
        assert dict(os.environ) == before
        if os.name == "nt":
            from auto_ontology.infra import windows_files

            assert directory.is_dir()
            with windows_files.private_directory(directory):
                pass
        else:
            assert directory.stat().st_mode & 0o777 == 0o700
        assert service.url.startswith("http://127.0.0.1:")
        assert __version__.encode() in _read(service.url)
        assert json.loads(_read(service.url + "/api/version")) == {
            "version": __version__
        }
        assert json.loads(_read(service.url + "/api/health/live")) == {"status": "ok"}
        health = json.loads(_read(service.url + "/api/health"))
        assert health["queryable"] is False
        assert health["version"] == __version__
        with pytest.raises(RuntimeError, match="Querying is unavailable"):
            service.wait_until_queryable(timeout=1)
        with pytest.raises(HTTPError) as error:
            _read(service.url + "/api/connections")
        assert error.value.code == 401
    assert dict(os.environ) == before
    service.stop()
    for file in directory.glob("ontology.sqlite3*"):
        for secret in (b"private-password", b"private-key", b"private-source"):
            assert secret not in file.read_bytes()
    with pytest.raises(RuntimeError, match="not started"):
        _ = service.url
    with service:
        assert _read(service.url)


def test_health_detects_revision_drift(tmp_path):
    directory = tmp_path / "instance"
    with OntologyService(data_dir=directory, port=0) as service:
        with closing(sqlite3.connect(directory / "ontology.sqlite3")) as db, db:
            db.execute("UPDATE alembic_version SET version_num='future'")
        with pytest.raises(HTTPError) as error:
            _read(service.url + "/api/health")
        assert error.value.code == 503
        assert json.load(error.value)["status"] == "degraded"
        assert json.loads(_read(service.url + "/api/health/live")) == {"status": "ok"}


def test_directory_lock_released_even_on_exception(tmp_path):
    settings = {"data_dir": tmp_path / "data", "port": 0}
    second = OntologyService(**settings)
    with pytest.raises(LookupError, match="body"):
        with OntologyService(**settings):
            with pytest.raises(RuntimeError, match="Another instance"):
                second.start()
            raise LookupError("body")
    with second:
        assert _read(second.url)


def test_port_conflict_releases_directory(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as occupied:
        port = occupied.getsockname()[1]
        service = OntologyService(port=port, data_dir=tmp_path / "data")
        with pytest.raises(RuntimeError, match=f"Port {port} is already in use"):
            service.start()
    with service:
        assert service.url.endswith(f":{port}")


def test_interrupt_during_startup_reaps_child(tmp_path):
    service = OntologyService(data_dir=tmp_path / "data", port=0)
    children = []
    spawn = subprocess.Popen

    def record(*args, **kwargs):
        child = spawn(*args, **kwargs)
        children.append(child)
        return child

    with (
        patch("subprocess.Popen", record),
        patch.object(socket.socket, "makefile", side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        service.start()
    assert len(children) == 1 and children[0].returncode is not None
    with service:
        assert _read(service.url)


def test_windows_socketpair_rejects_unexpected_peer(tmp_path: Path) -> None:
    service = OntologyService(data_dir=tmp_path / "data", port=0)
    control, child = MagicMock(), MagicMock()
    control.getpeername.return_value = ("127.0.0.1", 45520)
    child.getsockname.return_value = ("127.0.0.1", 45521)
    with (
        patch("py_ontology.service.sys", SimpleNamespace(platform="win32")),
        patch("socket.socketpair", return_value=(control, child)),
        patch("subprocess.Popen") as spawn,
        pytest.raises(ConnectionError, match="Unexpected control socket peer"),
    ):
        service.start()
    spawn.assert_not_called()
    control.sendall.assert_not_called()
    control.close.assert_called_once()


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_windows_startup_failure_reaps_interpreter(
    tmp_path: Path, error: type[BaseException]
) -> None:
    service = OntologyService(data_dir=tmp_path / "data", port=0)
    interpreter = SimpleNamespace(
        platform="win32", executable="venv/python.exe", _base_executable="python.exe"
    )
    control, child = MagicMock(), MagicMock()
    control.getpeername.return_value = child.getsockname.return_value
    child.getpeername.return_value = control.getsockname.return_value
    if error is OSError:
        child.share.side_effect = OSError("share failed")
    with (
        patch("py_ontology.service.sys", interpreter),
        patch("socket.socketpair", return_value=(control, child)),
        patch("select.select", side_effect=KeyboardInterrupt),
        patch("subprocess.CREATE_NEW_PROCESS_GROUP", 512, create=True),
        patch("subprocess.Popen") as spawn,
        pytest.raises(error),
    ):
        service.start()
    command = spawn.call_args.args[0]
    options = spawn.call_args.kwargs
    assert command == ["python.exe", "-P", "-m", "py_ontology._server"]
    assert options["env"]["__PYVENV_LAUNCHER__"] == interpreter.executable
    assert "private-password" not in repr(options)
    assert options["stdin"] == subprocess.PIPE
    assert "pass_fds" not in options
    child.share.assert_called_once_with(spawn.return_value.pid)
    if error is KeyboardInterrupt:
        pipe = spawn.return_value.stdin.__enter__.return_value
        pipe.write.assert_called_once_with(child.share.return_value)
    control.close.assert_called_once()
    spawn.return_value.wait.assert_called_once()


def test_owner_disconnect_shuts_down_listener(tmp_path: Path) -> None:
    with OntologyService(data_dir=tmp_path / "data", port=0) as service:
        assert service._control is not None and service._process is not None
        service._control.close()
        assert service._process.wait(timeout=10) == 0


def test_unexpected_exit_reported_and_lock_released(tmp_path: Path):
    service = OntologyService(data_dir=tmp_path / "data", port=0)
    with service:
        process = service._process
        assert process is not None
        process.kill()
        with pytest.raises(RuntimeError, match="exited unexpectedly"):
            service.wait()
    with service:
        assert _read(service.url)
