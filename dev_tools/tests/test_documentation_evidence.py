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


def test_declared_key_columns_stay_distinct_from_observed_measures(
    tmp_path: Path,
) -> None:
    path = tmp_path / "sensors.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE buffer (slot, bytes, used, PRIMARY KEY (slot, bytes))")
        db.execute("INSERT INTO buffer VALUES (1, 2, 3)")
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        facts = _snapshot.read(
            source, {"buffer": ["slot", "bytes", "used"]}, examples=False
        )["buffer"].facts
    assert facts["C0"]["primary_key"] and facts["C1"]["primary_key"]
    assert "primary_key" not in facts["C2"]
    assert all(facts[f"C{i}"]["withheld"] == "minimum support" for i in range(3))


@pytest.mark.parametrize(
    ("tail", "expected"),
    [
        ([None, 0], (True, True)),
        ([-1], (False, True)),
        ([1.0], (True, False)),
        ([-1.5], (False, False)),
        (["1"], (None, None)),
    ],
)
def test_numeric_shape_preserves_privacy_and_storage(
    tail: list[_snapshot.Value], expected: tuple[bool | None, bool | None]
) -> None:
    profile: _snapshot.Record = {}
    _snapshot._profile(profile, [1] * _snapshot.MIN_SUPPORT + tail, False, False)
    assert (profile.get("nonnegative"), profile.get("integral")) == expected
    assert not {"range", "quartiles_lower", "all_value_counts"} & profile.keys()
    suppressed: _snapshot.Record = {}
    _snapshot._profile(suppressed, [1], False, False)
    assert suppressed == {"withheld": "minimum support"}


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


def _network(
    path: Path, reverse: bool = False
) -> tuple[dict[str, list[str]], list[_snapshot.Link]]:
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE mode(mid,code);
        CREATE TABLE zone(zid,label);
        CREATE TABLE probe(pid,label,zid);
        CREATE TABLE reading(mode_ref,sensor_ref);
        """)
        fixtures = {
            "mode": [(5, "AA"), (9, "degraded")],
            "zone": [(1, "coast"), (2, "inland")],
            "probe": [(11, "Alpha", 1), (22, "Zulu", 1), (33, "Bravo", 2)],
            "reading": [(5, 11)] * 501 + [(5, 22)] * 500 + [(9, 33)],
        }
        for table, rows in fixtures.items():
            db.executemany(
                f'INSERT INTO "{table}" VALUES ({",".join("?" * len(rows[0]))})',
                rows[::-1] if reverse else rows,
            )
        fields = {
            name: [r[1] for r in db.execute(f'PRAGMA table_info("{name}")')]
            for name in fixtures
        }
    return fields, [
        ("reading", "mode_ref", "mode", "mid"),
        ("reading", "sensor_ref", "probe", "pid"),
        ("probe", "zid", "zone", "zid"),
    ]


def test_minority_and_direction_across_three_links(tmp_path: Path) -> None:
    from py_ontology.documentation.evidence import collect

    results = []
    for reverse in (False, True):
        path = tmp_path / f"network-{reverse}.sqlite"
        fields, links = _network(path, reverse)
        with closing(SQLiteDatabase(str(path), read_only=True)) as db:
            results.append(collect(db, fields, links, include_examples=True))
            assert "degraded" not in json.dumps(collect(db, fields, links))
            unlinked = collect(db, fields, links[1:], include_examples=True)
            assert "mode.code" not in json.dumps(unlinked["zone"])
    assert results[0] == results[1]
    data = results[0]
    (direct,) = [
        r for r in data["reading"]["evidence"].values() if r.get("group") == "mode.code"
    ]
    assert direct["counts"] == [["AA", 1001], ["degraded", 1]]
    for hops, name, n, example in [(2, "probe", 2, "Bravo"), (3, "zone", 1, "inland")]:
        (dist,) = [
            r for r in data[name]["evidence"].values() if r.get("group") == "mode.code"
        ]
        assert dist["path"] == [list(link) for link in links[:hops]]
        assert dist["linked_examples_for_label"]["degraded"] == [example]
        assert dict(dist["distinct_records_by_category"]) == {"AA": n, "degraded": 1}
    assert data["reading"]["evidence"]["T"]["key_pair"]["distinct_pairs"] == 3
    assert "bridge_peer" not in json.dumps(data["reading"])


@pytest.mark.parametrize(
    "case",
    ["valid", "null", "extra", "self", "same_parent", "ambiguous", "failed_peer"],
)
def test_bridge_peers_require_independent_complete_bindings(
    tmp_path: Path, case: str
) -> None:
    from py_ontology.documentation.evidence import collect

    path = tmp_path / "assignments.sqlite"
    fields = {
        "assignment": ["crew_ref", "zone_ref"],
        "crew": ["number"],
        "zone": ["code"],
    }
    links = [
        ("assignment", "crew_ref", "crew", "number"),
        ("assignment", "zone_ref", "zone", "code"),
    ]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE crew(number);
            CREATE TABLE zone(code);
            CREATE TABLE assignment(crew_ref,zone_ref);
            INSERT INTO crew VALUES ('east'), ('west');
            INSERT INTO zone SELECT number FROM crew;
            INSERT INTO assignment VALUES ('east','west'), ('west','west');
        """)
        if case == "null":
            db.execute("INSERT INTO assignment VALUES ('east',NULL)")
        elif case == "extra":
            db.execute("ALTER TABLE assignment ADD COLUMN duration")
            fields["assignment"].append("duration")
        elif case == "self":
            links[1] = ("assignment", "zone_ref", "assignment", "crew_ref")
        elif case == "same_parent":
            links[1] = ("assignment", "zone_ref", "crew", "number")
        elif case == "ambiguous":
            links.append(("assignment", "crew_ref", "zone", "code"))
        elif case == "failed_peer":
            db.execute("DELETE FROM zone WHERE code='west'")
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        result = collect(db, fields, links)
    if case != "valid":
        assert "bridge_peer" not in json.dumps(result)
        return
    for label, parent, peer in (
        ("L0", "crew", dict(parent="zone", reference="zone_ref", target="code")),
        ("L1", "zone", dict(parent="crew", reference="crew_ref", target="number")),
    ):
        for name in ("assignment", parent):
            assert result[name]["evidence"][label]["bridge_peer"] == peer
    assert "west" not in json.dumps(result)


@pytest.mark.parametrize("invalid", ["orphan", "duplicate", "missing"])
def test_failed_recheck_never_reaches_context(tmp_path: Path, invalid: str) -> None:
    from py_ontology.documentation.evidence import collect

    path = tmp_path / "bad.sqlite"
    fields, links = _network(path)
    with closing(sqlite3.connect(path)) as db, db:
        if invalid == "orphan":
            db.execute("INSERT INTO reading VALUES(4,11)")
        elif invalid == "duplicate":
            db.execute("INSERT INTO mode VALUES(5,'critical')")
        else:
            fields["mode"].remove("mid")
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        data = collect(db, fields, links[:1], include_examples=True)
    assert not any(
        k.startswith(("L", "D", "V", "R")) for r in data.values() for k in r["evidence"]
    )
    assert data["reading"]["evidence"]["T"]["omissions"]


def test_self_link_and_large_null_key_alignment(tmp_path: Path) -> None:
    from py_ontology.documentation.evidence import collect

    path = tmp_path / "self.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE node(id,parent);
        INSERT INTO node VALUES(9007199254740992,NULL),(9007199254740993,9007199254740992),(2,9007199254740993);
        """)
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        data = collect(
            db, {"node": ["id", "parent"]}, [("node", "parent", "node", "id")]
        )
    rel = data["node"]["evidence"]["L0"]
    assert rel["null_child_keys"] == 1 and rel["referenced_parents"] == 2
    assert rel["reference"] == "parent" and rel["target"] == "id"


def test_hidden_minorities_and_sampling_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from py_ontology.documentation.evidence import collect

    path = tmp_path / "hidden.sqlite"
    fields, links = _network(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            ALTER TABLE mode ADD COLUMN apiToken;
            UPDATE mode SET apiToken='unprintable';
            ALTER TABLE reading ADD COLUMN label;
            UPDATE reading SET label=CASE mode_ref WHEN 5 THEN 'OK' ELSE 'Outlier' END;
        """)
    fields["mode"].append("apiToken")
    fields["reading"].append("label")
    monkeypatch.setattr(_snapshot, "is_local", lambda: True)
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        queries = []
        db._conn.set_trace_callback(queries.append)
        for opt_out in (
            "distinct_value_probing_enabled",
            "columns_sample_values_enabled",
        ):
            monkeypatch.setattr(
                _snapshot, "is_flag_enabled", lambda key: key != opt_out
            )
            data = collect(db, fields, links, include_examples=True)
            assert data == collect(db, fields, links, include_examples=False)
            facts = data["reading"]["evidence"]
            assert facts["C2"]["mixed_text_shapes"] and "text_shapes" not in facts["C2"]
            assert not any(
                k.startswith("D") for t in data.values() for k in t["evidence"]
            )
            assert not any(
                v in json.dumps(data)
                for v in ["degraded", "unprintable", "Outlier", "Alpha"]
            )
            assert len([k for k in facts if k.startswith("L")]) == 2
        assert "apiToken" not in " ".join(queries)


def test_unsupported_collation_and_composite_not_split(tmp_path: Path) -> None:
    from py_ontology.documentation.evidence import collect

    path = tmp_path / "types.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE region(a,b,UNIQUE(a,b));
            CREATE TABLE owner(code TEXT COLLATE NOCASE);
            CREATE TABLE device(x,y,z,FOREIGN KEY(x,y) REFERENCES region(a,b));
            INSERT INTO region VALUES(1,10),(2,20);
            INSERT INTO owner VALUES('a'),('A');
            INSERT INTO device VALUES(1,10,'a'),(2,20,'A');
        """)
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        data = collect(
            db,
            {"region": ["a", "b"], "owner": ["code"], "device": ["x", "y", "z"]},
            [
                ("device", "x", "region", "a"),
                ("device", "y", "region", "b"),
                ("device", "z", "owner", "code"),
            ],
            include_examples=True,
        )
    facts = data["device"]["evidence"]
    assert not any(k.startswith("L") for k in facts)
    assert "unsupported text key collation" in facts["T"]["omissions"]
    assert "composite foreign key requires tuple comparison" in facts["T"]["omissions"]
    assert "distinct" not in data["owner"]["evidence"]["C0"]
