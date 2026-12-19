# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""SQLite documentation observation and disclosure controls."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import _snapshot


def _source(path: Path) -> None:
    with closing(sqlite3.connect(path)) as source, source:
        source.executescript("""
            CREATE TABLE "order"("run""id", marker, score, observed, api_token, raw, invisible);
            CREATE VIEW echo AS SELECT * FROM "order";
        """)
        source.executemany(
            'INSERT INTO "order" VALUES (?,?,?,?,?,?,?)',
            [
                (
                    i,
                    "LOW"
                    if i < 998
                    else [" ", "mixedLabel", None, "LateEvent"][i - 998],
                    i + 99999,
                    f"2025-03-{1 + i % 10:02}",
                    "private_token",
                    "x" * 300,
                    "omitted",
                )
                for i in range(1002)
            ],
        )


def test_snapshot_access_and_projection(tmp_path: Path) -> None:
    path = tmp_path / "snapshot.sqlite"
    _source(path)
    original = path.read_bytes()
    fields = {
        "order": ['run"id', "marker", "score", "observed", "api_token", "raw", "ghost"],
        "echo": ["marker"],
    }
    with closing(SQLiteDatabase(str(path))) as writer:
        with pytest.raises(ValueError, match="read-only"):
            _snapshot.read(writer, fields, examples=True)
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        private = _snapshot.read(source, fields, examples=False)["order"].packet
        text = json.dumps(private)
        assert not any(
            word in text
            for word in ["LateEvent", "99999", "2025-03", "private_token", "omitted"]
        )
        assert private["evidence"]["C1"]["blanks"] == 1
        assert private["evidence"]["C1"]["nulls"] == 1
        packets = _snapshot.read(source, fields, examples=True)
        facts = packets["order"].facts
        assert ["LateEvent", 1] in facts["C1"]["all_value_counts"]
        assert facts["C1"]["text_shapes"]["longer or mixed-case string"] == 2
        assert facts["C0"]["range"] == [0, 1001]
        assert facts["C2"]["quartiles_lower"] == [100249, 100499, 100749]
        assert facts["C3"]["temporal_range"] == ["2025-03-01", "2025-03-10"]
        assert "private_token" not in json.dumps(facts)
        assert "invisible" not in json.dumps(facts)
        assert facts["C5"]["coverage"] == facts["C6"]["coverage"] == "skipped"
        assert packets["echo"].facts["T"]["coverage"] == "skipped"
        assert not source._conn.in_transaction
    assert original == path.read_bytes()


def test_prefix_cannot_prove_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "truncated.sqlite"
    _source(path)
    monkeypatch.setattr(_snapshot, "MAX_ROWS", 5)
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        table = _snapshot.read(source, {"order": ["marker"]}, examples=False)["order"]
        assert table.facts["T"]["coverage"] == "sample"
        assert table.facts["C0"]["withheld"] == "minimum support"
        assert not table.columns


def test_disabled_cancelled_and_expired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "control.sqlite"
    _source(path)
    monkeypatch.setattr(_snapshot, "is_local", lambda: True)
    fields = {"order": ["marker"]}
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        monkeypatch.setattr(
            _snapshot,
            "is_flag_enabled",
            lambda key: key != "columns_sample_values_enabled",
        )
        hidden = _snapshot.read(source, fields, examples=True)["order"].facts
        assert "LateEvent" not in json.dumps(hidden)
        monkeypatch.setattr(
            _snapshot, "is_flag_enabled", lambda key: key != "data_profiling_enabled"
        )
        assert (
            "profiling disabled"
            in _snapshot.read(source, fields, examples=True)["order"].facts["T"][
                "omissions"
            ]
        )
        monkeypatch.setattr(_snapshot, "is_flag_enabled", lambda key: True)
        monkeypatch.setattr(_snapshot, "SNAPSHOT_SECONDS", 0)
        assert (
            _snapshot.read(source, fields, examples=True)["order"].facts["T"][
                "coverage"
            ]
            == "skipped"
        )
        monkeypatch.setattr(_snapshot, "is_cancelled", lambda: True)
        with pytest.raises(InterruptedError):
            _snapshot.read(source, fields, examples=True)
        assert not source._conn.in_transaction
