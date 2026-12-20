# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Role suggestions should follow actual, complete local links."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import evidence, grounding, pipeline, review, roles

Row = dict[str, Any]


def _read(path: Path) -> Row:
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        packets = evidence.collect(
            db,
            {
                "Parcel": ["no", "area", "kind"],
                "Zone": ["area", "label"],
                "LandUse": ["kind", "label"],
            },
            [("Parcel", "area", "Zone", "area"), ("Parcel", "kind", "LandUse", "kind")],
            include_examples=True,
        )
    return {k: pipeline._model_packet(v)["evidence"] for k, v in packets.items()}


@pytest.fixture
def parcels(tmp_path: Path) -> Path:
    path = tmp_path / "area.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE Parcel(no, area, kind);
        INSERT INTO Parcel VALUES(1,1,1),(2,1,2),(3,2,1),(4,2,2);
        CREATE TABLE Zone(area, label);
        INSERT INTO Zone VALUES(1,'north'),(2,'south');
        CREATE TABLE LandUse(kind, label);
        INSERT INTO LandUse VALUES(1,'trees'),(2,'field');
        """)
    return path


def test_local_classifications_and_target_roles_are_checked(parcels: Path) -> None:
    facts = _read(parcels)
    local = facts["Parcel"]
    role = roles.guidance("T", local)
    assert role and role["text"] == "One parcel record classified by zone and land use."
    assert set(role["refs"]) == {"L0", "D0.1", "L1", "D1.1"}
    assert not review._problem(
        "T",
        review.Definition(**role, basis="inferred"),
        local,
        grounding.context(local),
    )
    assert roles.guidance("C1", local) is None
    assert roles.guidance("T", facts["Zone"]) is None
    assert roles.guidance("C0", facts["Zone"]) == dict(
        text="Identifier of this zone record.", refs=["L0"]
    )
    assert roles.guidance("C1", facts["Zone"]) is None
    local["T"]["coverage"] = "sample"
    assert roles.guidance("T", local) is None
    facts["Zone"]["C0"]["withheld"] = "minimum support"
    assert roles.guidance("C0", facts["Zone"]) is None
    with closing(sqlite3.connect(parcels)) as db, db:
        db.execute("UPDATE Parcel SET area=NULL WHERE no=1")
        db.execute("UPDATE LandUse SET label=NULL WHERE kind=2")
    assert roles.guidance("T", _read(parcels)["Parcel"]) is None


def test_cited_axes_are_not_a_list_of_examples(parcels: Path) -> None:
    facts = _read(parcels)["Parcel"]
    refs = {"D0.1", "L0", "D1.1", "L1"}
    text = "One catalogued parcel, classified by zone and land use."
    assert not grounding.category_problem("T", text, facts, refs)
    reverse = "One recorded parcel, classified by land use and zone."
    assert not grounding.category_problem("T", reverse, facts, refs)
    for key in refs:
        assert grounding.category_problem("T", text, facts, refs - {key})
        assert grounding.category_problem("T", reverse, facts, refs - {key})
    for bad in [
        text.replace("zone", "price"),
        text.replace("catalogued", "commercial"),
        text.replace("parcel,", "parcel, field or garden,"),
    ]:
        assert grounding.category_problem("T", bad, facts, refs)
    facts["D0.1"]["classified_rows"] -= 1
    assert grounding.category_problem("T", text, facts, refs)


@pytest.mark.parametrize(
    "draft,reason",
    [
        ("A residential parcel.", "qualifier"),
        ("A parcel, forest or field.", "subtypes"),
    ],
)
@pytest.mark.parametrize("decision", ["accept", "withhold"])
def test_disputed_table_gets_a_new_review_of_the_checked_role(
    parcels: Path,
    monkeypatch: pytest.MonkeyPatch,
    draft: str,
    reason: str,
    decision: str,
) -> None:
    facts = _read(parcels)["Parcel"]
    calls = []
    author = review.Author()

    def ask(data: Row, *, review: bool) -> Row:
        calls.append(data)
        if not review:
            return {"T": definition}
        return {"T": verdict if "issues" in data else accepted}

    definition = review.Definition(text=draft, basis="inferred", refs=[])
    accepted = review.Verdict(
        decision="accept", text="", issue="", basis="inferred", refs=[]
    )
    verdict = accepted.model_copy(update={"decision": decision})
    monkeypatch.setattr(author, "ask", ask)
    result = review.describe(author, dict(slots={"T": "Parcel"}, evidence=facts))["T"]
    initial, first, retry = calls
    assert reason in first["conflicts"]["T"]
    assert retry["issues"] == first["conflicts"]
    assert retry["draft"] == initial["suggestions"]
    assert retry["conflicts"] == {}
    assert author.usage["local_redrafts"] == 1
    if decision == "accept":
        assert result["status"] == "reviewed"
        assert result["text"] == "One parcel record classified by zone and land use."
        assert set(result["refs"]) == {"T", "D0.1", "L0", "D1.1", "L1"}
    else:
        assert result["status"] == "withheld"
        assert not result["text"] and not result["refs"]


def test_self_reference_claim_does_not_infer_a_hierarchy(tmp_path: Path) -> None:
    path = tmp_path / "references.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE Note(ref, other);
        INSERT INTO Note VALUES(1,2),(2,1),(3,NULL);
        """)
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        facts = evidence.collect(
            db, {"Note": ["ref", "other"]}, [("Note", "other", "Note", "ref")]
        )["Note"]["evidence"]
    role = roles.guidance("T", facts)
    assert role and "same kind" in role["text"] and role["refs"] == ["L0"]
    assert not review._problem(
        "T",
        review.Definition(**role, basis="inferred"),
        facts,
        grounding.context(facts),
    )
    facts["L0"]["null_child_keys"] = 0
    assert not roles.guidance("T", facts)


def test_unsafe_names_and_shared_keys_are_left_open() -> None:
    facts = {
        "T": dict(table="Team", rows=20, coverage="full"),
        "C0": dict(
            field="ref", rows=20, coverage="full", distinct=20, nulls=0, blanks=0
        ),
        "L0": dict(
            child="Membership",
            reference="team",
            parent="Team",
            target="ref",
            parent_rows=20,
            matched_child_rows=15,
        ),
        "L1": dict(
            child="Team",
            reference="ref",
            parent="Group",
            target="ref",
            parent_rows=20,
            matched_child_rows=20,
        ),
    }
    assert not roles.guidance("C0", facts)
    del facts["L1"]
    assert roles.guidance("C0", facts)
    facts["T"]["table"] = facts["L0"]["parent"] = "<unsafe>"
    assert not roles.guidance("C0", facts)


def test_distinct_pairs_support_a_line_role_but_not_a_partial_pair() -> None:
    facts = {
        "T": dict(
            table="Visit Tasks",
            coverage="full",
            rows=14,
            key_pair=dict(
                complete_rows=14,
                distinct_pairs=14,
                via=["L1", "L0"],
                other_fields=["minutes"],
            ),
        ),
        "L0": dict(child="Visit Tasks", parent="Activities", matched_child_rows=14),
        "L1": dict(child="Visit Tasks", parent="Visits", matched_child_rows=14),
    }
    assert roles.row_alternative(facts, {}) == dict(
        text="One visit task record pairing one visit with one activity.",
        refs=["L1", "L0"],
    )
    facts["T"]["key_pair"]["distinct_pairs"] = 13
    assert not roles.row_alternative(facts, {})
    facts["T"]["key_pair"]["distinct_pairs"] = 14
    facts["L0"]["parent"] = "<hidden>"
    assert not roles.row_alternative(facts, {})
    facts["L0"]["parent"] = "Visits"
    assert not roles.row_alternative(facts, {})


def test_shared_parent_attribute_does_not_define_a_classifier(parcels: Path) -> None:
    facts = _read(parcels)["Parcel"]
    facts["L0"]["parent_rows"] = 4
    facts["L1"]["parent_rows"] = 3
    assert roles.guidance("T", facts) is None
    role = roles.row_alternative(facts, {})
    assert role and role["refs"] == ["L0", "L1"] and "zone" in role["text"]
    assert "classified" not in role["text"]
    facts["T"]["coverage"] = "sample"
    assert not roles.row_alternative(facts, {})


def test_one_distinct_attribute_per_entity_is_not_a_lookup(parcels: Path) -> None:
    with closing(sqlite3.connect(parcels)) as db, db:
        db.execute("ALTER TABLE Zone ADD COLUMN manager TEXT")
        db.execute(
            "UPDATE Zone SET manager = CASE WHEN area=1 THEN 'first' ELSE 'second' END"
        )
    with closing(SQLiteDatabase(str(parcels), read_only=True)) as db:
        facts = evidence.collect(
            db,
            {"Parcel": ["no", "area", "kind"], "Zone": ["area", "label", "manager"]},
            [("Parcel", "area", "Zone", "area")],
            include_examples=True,
        )["Parcel"]["evidence"]
    assert not roles.guidance("T", facts)
    role = roles.row_alternative(facts, {})
    assert role and "associated" in role["text"]


def test_group_role_requires_observed_participation_by_every_parent() -> None:
    facts = {
        "T": dict(table="Visits", coverage="full", rows=8),
        "L1": dict(
            child="Visit Tasks",
            parent="Visits",
            max_children=3,
            parent_rows=8,
            parents_without_children=0,
        ),
    }
    role = roles.row_alternative(facts, {})
    assert role == dict(
        text="One visit grouping related visit task records.", refs=["L1"]
    )
    facts["L1"]["parents_without_children"] = 2
    assert not roles.row_alternative(facts, {})
