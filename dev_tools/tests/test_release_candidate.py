# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise archive and test-index gates without using public credentials."""

from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo
from hashlib import sha256

import pytest

from dev_tools import release_candidate as release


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
