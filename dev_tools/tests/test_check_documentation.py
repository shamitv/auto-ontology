# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""A benchmark must neither change its input nor carry metadata across arms."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from dev_tools.check_documentation import _copy, _fingerprint


def test_ordered_bare_copy_preserves_storage_and_rows(tmp_path: Path) -> None:
    source = tmp_path / "input.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
            CREATE TABLE "index"(k INTEGER PRIMARY KEY, name TEXT UNIQUE);
            CREATE TABLE child("x""y" REFERENCES "index"(k), payload, n REAL);
            CREATE INDEX by_key ON child("x""y");
            CREATE VIEW exposed AS SELECT * FROM child;
            INSERT INTO "index" VALUES(1,'sample');
            INSERT INTO child VALUES(1, x'FF', 4), (NULL, '04', NULL);
        """)
    before = source.read_bytes()
    layout = tmp_path / "layout.json"
    layout.write_text(
        json.dumps({"index": ["name", "k"], "child": ["n", 'x"y', "payload"]})
    )
    bare = tmp_path / "bare.db"
    _copy(source, bare, True, layout)
    with closing(sqlite3.connect(bare)) as db:
        assert db.execute(
            "SELECT name FROM sqlite_schema ORDER BY name"
        ).fetchall() == [("child",), ("index",)]
        assert not db.execute("PRAGMA foreign_key_list(child)").fetchall()
        assert all(
            r[2:] == ("", 0, None, 0) for r in db.execute('PRAGMA table_info("index")')
        )
        assert db.execute("SELECT *, typeof(n) FROM child").fetchall() == [
            (4.0, 1, b"\xff", "real"),
            (None, None, "04", "null"),
        ]
        assert db.execute('SELECT * FROM "index"').fetchall() == [("sample", 1)]
    intact = tmp_path / "intact.db"
    _copy(source, intact, False)
    with closing(sqlite3.connect(intact)) as db:
        assert len(db.execute("PRAGMA foreign_key_list(child)").fetchall()) == 1
    assert _fingerprint(source) == _fingerprint(intact) != _fingerprint(bare)
    with closing(sqlite3.connect(intact)) as db, db:
        db.execute("UPDATE child SET payload=x'00' WHERE payload=x'FF'")
    assert _fingerprint(source) != _fingerprint(intact)
    assert source.read_bytes() == before


@pytest.mark.parametrize(
    "order", [{}, {"items": ["x", "x"]}, {"items": ["x", "unknown"]}]
)
def test_unsafe_layout_is_refused(tmp_path: Path, order: dict) -> None:
    path = tmp_path / "input.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE items(x,y)")
    layout = tmp_path / "layout.json"
    layout.write_text(json.dumps(order))
    with pytest.raises(ValueError, match="Layout"):
        _copy(path, tmp_path / "bare.db", True, layout)
