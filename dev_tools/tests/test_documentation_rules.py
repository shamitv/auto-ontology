# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Controlled numerical alternatives independent of any model or sample fixture."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation.evidence import collect
from py_ontology.documentation._snapshot import Record


def _experiment(
    path: Path,
    parents: list[tuple] | None = None,
    details: list[tuple] | None = None,
    *,
    alter: str = "",
    examples: bool = True,
) -> Record:
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE circuit(node, load);
            CREATE TABLE feeder(circuit_ref, load, duration);
        """)
        db.executemany(
            "INSERT INTO circuit VALUES (?,?)",
            parents if parents is not None else [(1, 14), (2, 15)],
        )
        db.executemany(
            "INSERT INTO feeder VALUES (?,?,?)",
            details if details is not None else [(1, 3, 2), (1, 8, 1), (2, 5, 3)],
        )
        if alter:
            db.executescript(alter)
        fields = {
            name: [r[1] for r in db.execute(f'PRAGMA table_info("{name}")')]
            for name in ("circuit", "feeder")
        }
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        packets = collect(
            db,
            fields,
            [("feeder", "circuit_ref", "circuit", "node")],
            include_examples=examples,
        )
    json.dumps(packets, allow_nan=False)
    return packets["feeder"]["evidence"]


def test_small_measures_do_not_bypass_default_suppression(tmp_path: Path) -> None:
    facts = _experiment(
        tmp_path / "small.sqlite", [(1, 42)], [(1, 42, 1)], examples=False
    )
    assert facts["C1"]["withheld"] == "minimum support"
    assert "L0" in facts
    assert not any(key.startswith(("R", "V")) for key in facts)


def test_varying_multiplier_and_repeated_key(tmp_path: Path) -> None:
    evidence = _experiment(tmp_path / "full.sqlite")
    r = evidence["R0"]
    assert r["status"] == "snapshot_consistent"
    assert not r["intent_confirmed"] and r["unit"] == "unverified"
    assert r["population"]["linked_unique_parents"] == 2
    assert [a["matched"] for a in r["alternatives"]] == [0, 0, 2]
    assert r["alternatives"][2]["factors"] == ["duration", "load"]
    v = evidence["V0.0"]
    assert (
        v["grain"] == "feeder"
        and v["mismatched"] == 3
        and v["status"] == "contradicted"
    )


def test_hidden_equivalence_is_ambiguous(tmp_path: Path) -> None:
    r = _experiment(
        tmp_path / "tied.sqlite",
        [(1, 11), (2, 5)],
        alter="UPDATE feeder SET duration=1",
    )["R0"]
    assert r["status"] == "ambiguous"
    assert [a["matched"] for a in r["alternatives"]] == [0, 2, 2]
    assert r["alternatives"][2]["constant_factors"] == ["duration"]


def test_repeated_parent_differs_from_sum_even_with_absent_group(
    tmp_path: Path,
) -> None:
    evidence = _experiment(
        tmp_path / "rows.sqlite",
        [(1, 8), (2, 15), (3, 55)],
        [(1, 8, 3), (1, 8, 5), (2, 15, 2)],
    )
    assert evidence["V0.0"]["matched"] == 3
    r = evidence["R0"]
    assert r["population"]["parents_without_children"] == 1
    a = r["alternatives"][1]
    assert a["status"] == r["status"] == "contradicted"
    assert not a["coverage_complete"] and a["mismatched"] == 1


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE feeder SET duration=NULL WHERE load=8",
        "UPDATE circuit SET load=NULL WHERE node=1",
        "INSERT INTO feeder VALUES(NULL,42,8)",
        "INSERT INTO circuit VALUES(3,42)",
    ],
)
def test_incomplete_evidence_never_confirms(tmp_path: Path, change: str) -> None:
    r = _experiment(tmp_path / "missing.sqlite", alter=change)["R0"]
    assert (
        r["status"] == "insufficient" and not r["alternatives"][-1]["coverage_complete"]
    )


def test_refunds_and_rounding(tmp_path: Path) -> None:
    r = _experiment(
        tmp_path / "refunded.sqlite",
        [(1, 0.1), (2, 0.5)],
        [(1, 0.3, 1), (1, -0.1, 2), (2, 0.125, 4)],
    )["R0"]
    assert r["status"] == "snapshot_consistent"
    assert r["alternatives"][-1]["residuals"] == {"equal": 2}
    altered = _experiment(tmp_path / "rounded.sqlite", [(1, 14.01), (2, 15)])["R0"]
    assert (
        altered["status"] == "contradicted"
        and altered["alternatives"][-1]["mismatched"] == 1
    )
    near = _experiment(tmp_path / "near.sqlite", [(1, 14.0000005), (2, 15)])["R0"]
    assert near["alternatives"][-1]["residuals"]["within_tolerance"] == 1


@pytest.mark.parametrize(
    "change",
    [
        "ALTER TABLE circuit ADD COLUMN currency_code; UPDATE circuit SET currency_code='X';",
        "ALTER TABLE circuit ADD COLUMN period; ALTER TABLE feeder ADD COLUMN period; UPDATE circuit SET period=1; UPDATE feeder SET period=2;",
    ],
)
def test_conflicting_units_and_periods(tmp_path: Path, change: str) -> None:
    facts = _experiment(tmp_path / "units.sqlite", alter=change)
    assert "R0" not in facts and "V0.0" not in facts
    assert "incompatible or variable units or periods" in facts["T"]["omissions"]


def test_identifier_exclusion(tmp_path: Path) -> None:
    r = _experiment(
        tmp_path / "keys.sqlite",
        alter="""
        ALTER TABLE feeder ADD COLUMN myRecordID;
        UPDATE feeder SET myRecordID=rowid;
        ALTER TABLE feeder ADD COLUMN category_code;
        UPDATE feeder SET category_code=duration;
    """,
    )["R0"]
    assert len(r["alternatives"]) == 3


@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM feeder",
        "INSERT INTO circuit VALUES(1,14)",
        "INSERT INTO feeder VALUES(3,8,2)",
    ],
)
def test_invalid_relationship_not_used(tmp_path: Path, change: str) -> None:
    facts = _experiment(tmp_path / "invalid.sqlite", alter=change)
    assert not any(k.startswith(("L", "R", "V")) for k in facts)


def test_compare_each_measure_in_its_own_context(tmp_path: Path) -> None:
    facts = _experiment(
        tmp_path / "units.db",
        alter="""
        ALTER TABLE circuit ADD COLUMN contents_per_unit;
        UPDATE circuit SET contents_per_unit='box of '||node;
        ALTER TABLE feeder ADD COLUMN duration_unit;
        UPDATE feeder SET duration_unit=CASE WHEN load=8 THEN 's' ELSE 'h' END;
    """,
    )
    assert facts["V0.0"]["mismatched"] == 3
    assert facts["V0.0"]["unit"] == "unverified"
    assert facts["R0"]["incompatible_alternatives"] == 2
    assert [x["factors"] for x in facts["R0"]["alternatives"]] == [["load"]]


def test_conflicting_measure_currency_cannot_create_a_match(tmp_path: Path) -> None:
    facts = _experiment(
        tmp_path / "currency.db",
        alter="""
        ALTER TABLE circuit ADD COLUMN load_currency;
        ALTER TABLE feeder ADD COLUMN load_currency;
        UPDATE circuit SET load_currency='A';
        UPDATE feeder SET load_currency=CASE WHEN load=8 THEN 'A' ELSE 'B' END;
    """,
    )
    assert "V0.0" not in facts and "R0" not in facts
