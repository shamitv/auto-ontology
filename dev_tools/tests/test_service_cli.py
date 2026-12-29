# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check foreground startup, configuration errors and shutdown from a shell."""

import os
import signal
import subprocess
import sys
from pathlib import Path
from queue import Queue
from threading import Thread

import pytest

from py_ontology import __version__
from py_ontology._instance import instance_lock
from py_ontology.service import _windows_interpreter

COMMAND = [sys.executable, "-m", "py_ontology"]
INTERRUPTS = (
    [signal.CTRL_BREAK_EVENT]
    if sys.platform == "win32"
    else [signal.SIGINT, signal.SIGTERM]
)


def _environment() -> dict[str, str]:
    keys = (
        "PATH",
        "SYSTEMROOT",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "TEMP",
        "TMP",
    )
    return {k: os.environ[k] for k in keys if k in os.environ}


def test_cli_information():
    for option in (
        ["--help"],
        ["start", "--help"],
        ["reindex", "--help"],
        ["--version"],
    ):
        output = subprocess.check_output([*COMMAND, *option], text=True)
        assert "py-ontology" in output
        if option == ["--version"]:
            assert output.strip() == f"py-ontology {__version__}"
        elif option[0] == "start":
            for flag in ("--config", "--data-dir", "--host", "--port", "--log-level"):
                assert flag in output
            assert "--reasoning-model" in output and "--reasoning-endpoint" in output
        elif option[0] == "reindex":
            assert "--reasoning" not in output
        else:
            assert "start" in output
        if option[0] in ("start", "reindex"):
            assert "--embed-model" in output and "--embed-endpoint" in output
            assert "api-key" not in output


@pytest.mark.parametrize(
    ("args", "code", "message"),
    [
        (["start", "--reasoning-model", "chat"], 1, "--reasoning-endpoint"),
        (["reindex", "--embed-model", "vec"], 1, "--embed-endpoint"),
        (["start", "--embed-endpoint", "https://other.invalid"], 1, "--embed-model"),
        (["start", "--reasoning-api-key", "secret"], 2, "unrecognized"),
        (["reindex", "--embed-api-key=secret"], 2, "unrecognized"),
        (["--reasoning-api-key", "secret", "start"], 2, "unrecognized"),
        (["--embed-api-key", "secret", "reindex"], 2, "unrecognized"),
        (["reindex", "--reasoning-model", "chat"], 2, "unrecognized"),
        (
            [
                "start",
                "--embed-endpoint",
                "https://user:secret@host",
                "--embed-model",
                "vec",
            ],
            1,
            "Invalid embedding",
        ),
    ],
)
def test_invalid_model_flags_omit_values(
    args: list[str], code: int, message: str, tmp_path: Path
) -> None:
    env = _environment()
    if "--embed-endpoint" in args:
        env.update(
            EMBED_ENDPOINT="https://current.invalid",
            EMBED_MODEL="old",
            EMBED_API_KEY="secret",
        )
    result = subprocess.run(
        [*COMMAND, *args, "--data-dir", str(tmp_path / "unused")],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
    )
    assert result.returncode == code
    assert message in result.stderr
    assert "secret" not in result.stdout + result.stderr
    assert not (tmp_path / "unused").exists()


@pytest.mark.parametrize("signum", INTERRUPTS)
def test_cli_stops_child_and_releases_lock(tmp_path, signum, request):
    config = tmp_path / "ontology.toml"
    config.write_text('data_dir = "private"\nport = 3010\nlog_level = "ERROR"\n')
    env = _environment()
    command = COMMAND
    flags = 0
    if sys.platform == "win32":
        import ctypes

        # Target just this CLI process group on console-less CI runners too.
        kernel = ctypes.windll.kernel32
        if not kernel.GetConsoleCP():
            assert kernel.AllocConsole()
            request.addfinalizer(kernel.FreeConsole)
        command = [_windows_interpreter(env), "-m", "py_ontology"]
        flags = subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen(
        [*command, "start", "--config", str(config), "--port", "0"],
        creationflags=flags,
        env={
            **env,
            "PY_ONTOLOGY_PORT": "3011",
            "AUTO_ONTOLOGY_ADMIN_EMAIL": "owner@example.org",
            "AUTO_ONTOLOGY_ADMIN_PASSWORD": "private-password",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Windows select() accepts sockets only.
        lines: Queue[str] = Queue()
        Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True).start()
        line = lines.get(timeout=40)
        assert f"{__version__} (development) at http://127.0.0.1:" in line
        assert int(line.strip().rsplit(":", 1)[1]) > 0
        directory = tmp_path / "private"
        assert directory.is_dir()
        with (
            pytest.raises(RuntimeError, match="Another instance"),
            instance_lock(directory),
        ):
            pytest.fail("CLI failed to lock its configured directory")
        process.send_signal(signum)
        _, errors = process.communicate(timeout=10)
        assert process.returncode == 0, errors
        assert not errors
        with instance_lock(directory):
            pass
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)


def test_cli_reports_startup_errors_without_printing_secrets(tmp_path):
    config = tmp_path / "bad.toml"
    config.write_text('admin_password = "private-password"\nhost = "0.0.0.0"\n')
    result = subprocess.run(
        [*COMMAND, "start", "--config", str(config)],
        capture_output=True,
        env=_environment(),
        text=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert "loopback" in result.stderr
    assert "Traceback" not in result.stderr
    assert "private-password" not in result.stderr


def test_reindex_ownership_and_configuration(tmp_path: Path) -> None:
    from py_ontology._storage import open_storage

    directory = tmp_path / "private"

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*COMMAND, "reindex", "--data-dir", str(directory), *args],
            capture_output=True,
            text=True,
            env=_environment(),
            timeout=20,
        )

    assert "No existing" in run("--status").stderr
    assert not directory.exists()
    with instance_lock(directory), open_storage(directory):
        assert "Another instance" in run("--status").stderr
    assert "No vector generations" in run("--status").stdout
    status = run(
        "--status", "--embed-endpoint", "http://127.0.0.1:1", "--embed-model", "vec"
    )
    assert status.returncode == 0
    assert "No vector generations" in status.stdout
    assert "EMBED_ENDPOINT" in run().stderr
    assert run("--status", "--force").returncode == 2
    assert "Unknown catalog" in run("--status", "--database", "other").stderr


def test_prompt_only_on_first_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from py_ontology import cli, ModelEndpoint, OntologyService
    from unittest.mock import Mock

    for key in ("AUTO_ONTOLOGY_ADMIN_EMAIL", "AUTO_ONTOLOGY_ADMIN_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    args = ["start", "--data-dir", str(tmp_path / "instance"), "--port", "0"]
    monkeypatch.setenv("REASONING_ENDPOINT", "https://chat.invalid")
    monkeypatch.setenv("REASONING_API_KEY", "private-key")
    args += [
        "--reasoning-model",
        "chat",
        "--embed-endpoint",
        "https://embed.invalid",
        "--embed-model",
        "vec",
    ]
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli.main(args) == 1
    assert "AUTO_ONTOLOGY_ADMIN_EMAIL" in capsys.readouterr().err
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    prompt = Mock(return_value="owner@example.org")
    password = Mock(return_value="a private password")
    monkeypatch.setattr("builtins.input", prompt)
    monkeypatch.setattr(cli, "getpass", password)

    def check_models(service: OntologyService) -> None:
        assert service.settings.reasoning == ModelEndpoint(
            "https://chat.invalid", "chat", "private-key"
        )
        assert service.settings.embedding == ModelEndpoint(
            "https://embed.invalid", "vec"
        )

    monkeypatch.setattr(OntologyService, "wait", check_models)
    assert cli.main(args) == 0
    assert cli.main(args) == 0
    prompt.assert_called_once()
    assert password.call_count == 2
    captured = capsys.readouterr()
    assert "a private password" not in captured.out + captured.err
    assert "private-key" not in captured.out + captured.err
