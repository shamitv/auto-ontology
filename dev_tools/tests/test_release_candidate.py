# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise archive and test-index gates without using public credentials."""

from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile, ZipInfo
from hashlib import sha256

import pytest
import yaml

from dev_tools import check_install, release_candidate as release


def test_only_required_installations_gate_testpypi() -> None:
    workflow = release.ROOT / ".github/workflows/py-ontology-candidate.yml"
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    assert jobs["testpypi"]["needs"] == "verify"
    assert jobs["verify"]["needs"] == "build"
    assert jobs["verify"]["runs-on"] == "ubuntu-latest"
    assert jobs["verify"]["strategy"]["matrix"] == {"python": ["3.12", "3.13"]}
    assert jobs["compatibility"]["continue-on-error"] is True
    assert jobs["compatibility"]["needs"] == "build"
    assert jobs["compatibility"]["strategy"]["matrix"]["os"] == [
        "macos-latest",
        "windows-latest",
    ]
    assert jobs["compatibility"]["strategy"]["matrix"]["python"] == ["3.12", "3.13"]
    steps = jobs["verify"]["steps"]
    assert steps == jobs["compatibility"]["steps"]
    assert steps[-1]["run"] == "python dev_tools/check_install.py --browser"


def test_windows_runs_the_same_installed_application_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        check_install, "sys", SimpleNamespace(platform="win32", executable="python.exe")
    )
    monkeypatch.setenv("SYSTEMROOT", "windows")
    run = Mock()
    monkeypatch.setattr(check_install.subprocess, "run", run)
    prefix = tmp_path / "venv"
    check_install.check(
        tmp_path / release.FILES[0],
        tmp_path,
        prefix,
        locked=False,
        browser=True,
    )
    binary = prefix / "Scripts"
    python = str(binary / "python.exe")
    _, install, check, version, wheel, workers, browser = run.call_args_list
    assert install.args[0][0] == python
    assert check.args[0] == (python, "-I", "-m", "pip", "check")
    assert version.args[0] == (str(binary / "py-ontology.exe"), "--version")
    assert version.kwargs["env"]["PATH"] == str(binary)
    assert version.kwargs["env"]["SYSTEMROOT"] == "windows"
    assert version.kwargs["env"]["LOCALAPPDATA"] == str(tmp_path)
    for call, script in [(wheel, "check_wheel.py"), (workers, "check_workers.py")]:
        assert call.args[0][:2] == (python, "-I")
        assert Path(call.args[0][2]).name == script
    assert browser.args[0] == ["node", "scripts/check-standalone.mjs", python]


@pytest.mark.parametrize(
    "path",
    [
        "a/../b",
        "/abs",
        "a/.npmrc",
        "x/node_modules/a",
        "x/key.pem",
        "a\\b",
        "user.sqlite",
        "x.js.map",
    ],
)
def test_unsafe_names(path: str) -> None:
    with pytest.raises(ValueError):
        release.check_name(path)


def test_linked_wheel(tmp_path: Path) -> None:
    path = tmp_path / "candidate.whl"
    with ZipFile(path, "w") as wheel:
        item = ZipInfo("linked.js")
        item.external_attr = 0o120777 << 16
        wheel.writestr(item, "target")
    with pytest.raises(ValueError):
        release.unpack_wheel(path)


@pytest.mark.parametrize(
    "spec", ["test @ git+https://example.org/test", "test @ file:///tmp/test.whl"]
)
def test_no_direct_requirements(spec: str) -> None:
    raw = f"Name: py-ontology\nVersion: {release.VERSION}\nRequires-Dist: {spec}\n"
    with pytest.raises(ValueError, match="direct reference"):
        release.metadata(raw.encode())


def test_index_compares_actual_bytes_and_refuses_version_reuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = []
    responses = {}
    for name in release.FILES:
        data = name.encode()
        (tmp_path / name).write_bytes(data)
        url = "https://test-files.pythonhosted.org/" + name
        responses[url] = data
        records.append(
            dict(
                filename=name,
                url=url,
                digests={"sha256": sha256(data).hexdigest()},
                size=len(data),
                yanked=False,
            )
        )

    def fetch(url: str, timeout: int) -> BytesIO:
        if url.endswith("/json"):
            return BytesIO(
                json.dumps({"releases": {release.VERSION: records}}).encode()
            )
        return BytesIO(responses[url])

    monkeypatch.setattr(release, "urlopen", fetch)
    release.check_index(tmp_path, release.TEST, uploaded=True)
    with pytest.raises(ValueError, match="already exists"):
        release.check_index(tmp_path, release.TEST, uploaded=False)
    responses[records[0]["url"]] = b"changed"
    with pytest.raises(ValueError, match="bytes differ"):
        release.check_index(tmp_path, release.TEST, uploaded=True)
