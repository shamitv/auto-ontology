# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check foreground startup, configuration errors and shutdown from a shell."""

import os
import select
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from py_ontology import __version__
from py_ontology._instance import instance_lock

COMMAND = [sys.executable, "-m", "py_ontology"]


def test_cli_information():
    for option in (["--help"], ["start", "--help"], ["--version"]):
        output = subprocess.check_output([*COMMAND, *option], text=True)
        assert "py-ontology" in output
        if option == ["--version"]:
            assert output.strip() == f"py-ontology {__version__}"
        elif option[0] == "start":
            for flag in ("--config", "--data-dir", "--host", "--port", "--log-level"):
                assert flag in output
        else:
            assert "start" in output


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_cli_stops_child_and_releases_lock(tmp_path, signum):
    config = tmp_path / "ontology.toml"
    config.write_text('data_dir = "private"\nport = 3010\nlog_level = "ERROR"\n')
    process = subprocess.Popen(
        [*COMMAND, "start", "--config", str(config), "--port", "0"],
        env={
            "PATH": os.environ["PATH"],
            "PY_ONTOLOGY_PORT": "3011",
            "AUTO_ONTOLOGY_ADMIN_EMAIL": "owner@example.org",
            "AUTO_ONTOLOGY_ADMIN_PASSWORD": "private-password",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert select.select([process.stdout], [], [], 20)[0], "startup timed out"
        line = process.stdout.readline()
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
        env={"PATH": os.environ["PATH"]},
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
            env={"PATH": os.environ["PATH"]},
            timeout=20,
        )

    assert "No existing" in run("--status").stderr
    assert not directory.exists()
    with instance_lock(directory), open_storage(directory):
        assert "Another instance" in run("--status").stderr
    assert "No vector generations" in run("--status").stdout
    assert "EMBED_ENDPOINT" in run().stderr
    assert run("--status", "--force").returncode == 2
    assert "Unknown catalog" in run("--status", "--database", "other").stderr


def test_prompt_only_on_first_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from py_ontology import cli, OntologyService
    from unittest.mock import Mock

    for key in ("AUTO_ONTOLOGY_ADMIN_EMAIL", "AUTO_ONTOLOGY_ADMIN_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    args = ["start", "--data-dir", str(tmp_path / "instance"), "--port", "0"]
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli.main(args) == 1
    assert "AUTO_ONTOLOGY_ADMIN_EMAIL" in capsys.readouterr().err
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    prompt = Mock(return_value="owner@example.org")
    password = Mock(return_value="a private password")
    monkeypatch.setattr("builtins.input", prompt)
    monkeypatch.setattr(cli, "getpass", password)
    monkeypatch.setattr(OntologyService, "wait", lambda self: None)
    assert cli.main(args) == 0
    assert cli.main(args) == 0
    prompt.assert_called_once()
    assert password.call_count == 2
    captured = capsys.readouterr()
    assert "a private password" not in captured.out + captured.err
