# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Smoke tests for files that must survive Python wheel packaging."""

from __future__ import annotations

import subprocess
from pathlib import Path
from zipfile import ZipFile

from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[2]
PERMISSION_RESOURCE = "auto_ontology/server/users/access.json"


def test_wheel_carries_runtime_resources(tmp_path: Path) -> None:
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(tmp_path)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    wheels = list(tmp_path.glob("*.whl"))
    assert len(wheels) == 1

    with ZipFile(wheels[0]) as wheel:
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

    source = (ROOT / "frontend" / "auth" / "access.json").read_bytes()
    assert packaged == source
