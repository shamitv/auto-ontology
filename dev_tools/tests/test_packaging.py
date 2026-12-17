# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Smoke tests for files that must survive Python wheel packaging."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[2]
PERMISSION_RESOURCE = "auto_ontology/server/users/access.json"


@pytest.fixture(scope="module")
def built_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("wheel")
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(output)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    (path,) = output.glob("py_ontology-*.whl")
    return path


def test_wheel_carries_runtime_resources(tmp_path: Path, built_wheel: Path) -> None:
    with ZipFile(built_wheel) as wheel:
        packaged = wheel.read(PERMISSION_RESOURCE)
        assert not any(
            name.startswith("alembic/")
            or "__pycache__" in name
            or name.endswith(".pyc")
            for name in wheel.namelist()
        )
        for path in (
            "auto_ontology/infra/feature_flags.json",
            "auto_ontology/semantic/prompts/system_prompt.txt",
            "auto_ontology/_vendor/ossie/LICENSE",
            "auto_ontology/_vendor/ossie/NOTICE",
            "py_ontology/static/index.html",
            "py_ontology/web/permissions.json",
            "auto_ontology/dal/migrations_sqlite/env.py",
            "auto_ontology/dal/migrations_sqlite/versions/local_001_catalog.sql",
            "auto_ontology/dal/migrations_sqlite/versions/local_002_application.sql",
            "auto_ontology/dal/migrations_sqlite/versions/local_004_vectors.sql",
        ):
            assert wheel.read(path) == (ROOT / path).read_bytes()
        assert (
            wheel.read("auto_ontology/_postgres/alembic.ini")
            == (ROOT / "alembic.ini").read_bytes()
        )
        wheel.extractall(tmp_path / "installed")

    migrations = tmp_path / "installed/auto_ontology/_postgres/alembic"
    assert (
        ScriptDirectory(str(migrations)).get_heads()
        == ScriptDirectory(str(ROOT / "alembic")).get_heads()
    )

    source = (ROOT / PERMISSION_RESOURCE).read_bytes()
    assert packaged == source


def test_wheel_installs_and_serves_outside_checkout(
    tmp_path: Path, built_wheel: Path
) -> None:
    # Install the locked production dependency set in a new environment.
    # pip must then satisfy all wheel requirements without Git or an index.
    prefix = tmp_path / "venv"
    subprocess.run(
        [
            "uv",
            "sync",
            "--locked",
            "--no-install-project",
            "--no-dev",
            "--python",
            sys.executable,
        ],
        env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(prefix)},
        cwd=ROOT,
        check=True,
    )
    outside = tmp_path / "outside"
    outside.mkdir()

    def run(*args: str) -> str:
        return subprocess.run(
            args,
            cwd=outside,
            env={"PATH": str(prefix / "bin"), "HOME": str(outside)},
            stdout=subprocess.PIPE,
            check=True,
            text=True,
            timeout=60,
        ).stdout

    run("python", "-m", "ensurepip")
    run("python", "-m", "pip", "install", "--no-index", str(built_wheel))
    run("python", "-m", "pip", "check")
    assert "start" in run("py-ontology", "--help")
    assert "--config" in run("py-ontology", "start", "--help")
    version = run("py-ontology", "--version").strip()
    assert (
        version == run("python", "-I", str(ROOT / "dev_tools/check_wheel.py")).strip()
    )
