# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

from contextlib import closing
from pathlib import Path, PureWindowsPath
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import duckdb
import pytest

from auto_ontology.connectors import local_files, registry
from auto_ontology.dal import documentation
from py_ontology._storage import open_storage
from py_ontology._sources import Source


@pytest.mark.parametrize("kind", ["sqlite", "duckdb"])
def test_windows_source_urls(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    # Exercise the Windows path grammar even on Linux and macOS.
    monkeypatch.setattr(local_files, "Path", PureWindowsPath)
    path = PureWindowsPath(r"D:\Data files\café #1 %2F.db")
    url = local_files.source_url(kind, path)
    assert url == f"{kind}:///D:/Data%20files/caf%C3%A9%20%231%20%252F.db"
    assert local_files.source_path(url) == path
    assert Source.startup(url).name == path.stem
    for native in (r"D:\data\demo.db", "D:/data/demo.db"):
        assert local_files.source_path(f"{kind}://{native}") == PureWindowsPath(native)


@pytest.mark.parametrize(
    "bad",
    [
        "sqlite://host/share/data.sqlite",
        "sqlite://%43%3A/data.sqlite",
        "sqlite:////server/share/data.sqlite",
        "sqlite:///%5C%5Cserver%5Cshare%5Cdata.sqlite",
        "sqlite:///C:/data.sqlite:stream",
        "sqlite:///C:/data.sqlite?mode=rw",
        "sqlite:///C:/data.sqlite#anchor",
        "sqlite:///C:/data%00.sqlite",
    ],
)
def test_reject_unsafe_windows_urls(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setattr(local_files, "Path", PureWindowsPath)
    with pytest.raises(ValueError):
        Source.startup(bad)
    with pytest.raises(documentation.Conflict):
        documentation._stamp(bad)


@pytest.mark.parametrize(
    "bad",
    [
        r"\\server\share\db.sqlite",
        r"\\?\C:\data\db.sqlite",
        r"\\.\C:\data\db.sqlite",
        r"C:db.sqlite",
        r"\data\db.sqlite",
        r"C:\data\db.sqlite:stream",
        r"C:\data\NUL.sqlite",
    ],
)
def test_reject_nonlocal_windows_paths(bad: str) -> None:
    with pytest.raises(ValueError):
        local_files.source_url("sqlite", PureWindowsPath(bad))


@pytest.mark.parametrize("kind", ["sqlite", "duckdb"])
def test_worker_scope_and_file_access(tmp_path: Path, kind: str) -> None:
    home = tmp_path / "instance"
    home.mkdir(mode=0o700)
    source = tmp_path / ("catalog #1 %2F." + kind)
    with closing((sqlite3 if kind == "sqlite" else duckdb).connect(str(source))) as db:
        db.execute("create table Artist (id int)")
    before = source.read_bytes()
    with open_storage(home):
        spec = Source.saved(
            dict(
                database="music",
                type=kind,
                path=str(source),
                table_allow_regex="Artist",
            )
        )
        assert Source.startup(spec.url).name == source.stem
        with closing(registry.create_connector(spec.url)) as direct:
            assert direct.execute("SELECT * FROM Artist").empty
        if kind == "sqlite":
            assert documentation._stamp(spec.url)[0][1] == source.stat().st_ino
        with closing(spec.open()) as reader, ThreadPoolExecutor(1) as pool:
            assert reader.database_name == "music" and reader.table_filter.active
            assert pool.submit(reader.execute, "SELECT * FROM Artist").result().empty
            for sql in (
                "DROP TABLE Artist",
                f"ATTACH '{home}/ontology.sqlite3' AS other",
            ):
                with pytest.raises((sqlite3.Error, duckdb.Error)):
                    pool.submit(reader.execute, sql).result()
        assert before == source.read_bytes()
        source.rename(tmp_path / "original")
        try:
            source.symlink_to(home / "ontology.sqlite3")
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Windows may require developer mode for symbolic links.
            source.hardlink_to(home / "ontology.sqlite3")
        with pytest.raises(ValueError):
            spec.open()
