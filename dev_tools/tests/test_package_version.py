# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Prevent a different version in each entry point."""

import json
import tomllib
from pathlib import Path

import pytest

import py_ontology
from auto_ontology.version import get_app_version
from py_ontology.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_app_versions(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["name"] == "py-ontology"
    version = project["version"]
    assert (
        json.loads((ROOT / "frontend/package.json").read_text())["version"] == version
    )
    monkeypatch.delenv("APP_VERSION", raising=False)
    assert get_app_version() == py_ontology.__version__ == version
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"py-ontology {version}"

    # Existing Helm deployments still supply the release version explicitly.
    monkeypatch.setenv("APP_VERSION", "chart-version")
    assert get_app_version() == "chart-version"
