# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

from contextlib import closing
from pathlib import Path
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import duckdb
import pytest

from py_ontology._storage import open_storage
from py_ontology._sources import Source


@pytest.mark.parametrize("kind", ["sqlite", "duckdb"])
def test_worker_scope_and_file_access(tmp_path: Path, kind: str) -> None:
    home = tmp_path / "instance"
    home.mkdir()
    source = tmp_path / ("catalog #1." + kind)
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
        assert Source.startup(spec.url).name == "catalog #1"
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
        source.symlink_to(home / "ontology.sqlite3")
        with pytest.raises(ValueError):
            spec.open()
