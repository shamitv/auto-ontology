# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Smoke tests for files that must survive Python wheel packaging."""

from __future__ import annotations

import os
import json
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import tarfile
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from alembic.script import ScriptDirectory
from packaging.requirements import Requirement

from dev_tools.check_install import runtime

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
        assert built_wheel.name.endswith("-py3-none-any.whl")
        (metadata,) = (p for p in wheel.namelist() if p.endswith(".dist-info/METADATA"))
        info = BytesParser().parsebytes(wheel.read(metadata))
        deps = [Requirement(s) for s in info.get_all("Requires-Dist", [])]
        (win32,) = (dep for dep in deps if dep.name == "pywin32")
        assert win32.marker is not None
        for platform in ("linux", "darwin", "win32"):
            assert win32.marker.evaluate({"sys_platform": platform}) == (
                platform == "win32"
            )
        packaged = wheel.read(PERMISSION_RESOURCE)
        manifest = json.loads(wheel.read("py_ontology/sources/manifest.json"))
        archive = wheel.read(
            "py_ontology/sources/frontend-" + manifest["version"] + ".tar.gz"
        )
        assert sha256(archive).hexdigest() == manifest["source_sha256"]
        with tarfile.open(fileobj=BytesIO(archive)) as tar:
            names = {item.name.split("/", 1)[1] for item in tar}
            assert {
                "standalone/main.tsx",
                "standalone/REBUILD.md",
                "index.html",
                "pnpm-lock.yaml",
                "vite.config.ts",
                "LICENSE",
            } <= names
            assert not any(
                name.startswith((".npmrc", ".env", "node_modules/", "out/", "app/api/"))
                for name in names
            )
        assets = {
            k.removeprefix("py_ontology/static/"): sha256(wheel.read(k)).hexdigest()
            for k in wheel.namelist()
            if k.startswith("py_ontology/static/")
        }
        assert assets == manifest["assets"]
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
    outside.mkdir(mode=0o700)
    python, cli, env = runtime(prefix, outside)

    def run(*args: str | Path) -> str:
        return subprocess.run(
            args,
            cwd=outside,
            env=env,
            stdout=subprocess.PIPE,
            check=True,
            text=True,
            timeout=240,
        ).stdout

    run(python, "-m", "ensurepip")
    run(python, "-m", "pip", "install", "--no-index", str(built_wheel))
    run(python, "-m", "pip", "check")
    assert "start" in run(cli, "--help")
    assert "--config" in run(cli, "start", "--help")
    version = run(cli, "--version").strip()
    assert version == run(python, "-I", str(ROOT / "dev_tools/check_wheel.py")).strip()
    run(python, "-I", str(ROOT / "dev_tools/check_workers.py"))
