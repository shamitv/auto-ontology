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
    assert roles.row_alternative(facts, {}) == dict(
        text="One visit task associated with one visit and one activity.",
        refs=["L1", "L0"],
    )
    facts["T"]["key_pair"]["other_fields"] = []
    assert not roles.row_alternative(facts, {})
    facts["T"]["key_pair"]["other_fields"] = ["minutes"]
    facts["T"]["key_pair"]["complete_rows"] = 13
    assert not roles.row_alternative(facts, {})
    facts["T"]["key_pair"]["complete_rows"] = 14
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


@pytest.fixture
def auditors() -> Row:
    assignment = dict(
        child="Inspections",
        reference="ReviewedBy",
        parent="Auditors",
        target="AuditorID",
        child_rows=6,
        parent_rows=2,
        matched_child_rows=6,
        parents_without_children=0,
        null_child_keys=0,
        max_children=3,
    )
    return dict(
        T=dict(table="Auditors", coverage="full", rows=2),
        L0=dict(assignment, child="Recent", view_link=True),
        L1=assignment,
    )


def test_named_references_preserve_the_direction_of_both_roles(auditors: Row) -> None:
    assert roles.role_links(auditors) == ["L1"]
    assert not roles.guidance("T", auditors)
    assert not roles.row_alternative(auditors, {})
    auditors["L1"]["reference"] = "auditor_id"
    assert not roles.role_links(auditors)
    assert roles.guidance("T", auditors)["refs"] == ["L1"]
    auditors["L2"] = dict(
        child="Auditors",
        reference="MentorKey",
        parent="Staff",
        target="StaffKey",
        child_rows=2,
        matched_child_rows=2,
        null_child_keys=0,
    )
    assert roles.role_links(auditors) == ["L2"]
    assert roles.row_alternative(auditors, {}) == dict(
        text="One auditor with an assigned mentor.", refs=["L2"]
    )
    assert grounding.role_problem(
        "One auditor with an assigned supervisor.", auditors, {"L2"}, ["L2"]
    )
    assert not roles.assignment_problem(
        "A lab assigned a field instructor.", "field instr"
    )
    assert roles.assignment_problem("A lab assigned a music instructor.", "field instr")
    for refs in (["L1", "L2"], ["L2"]):
        assert grounding.role_problem(
            "An auditor who schedules inspections and has a mentor.",
            auditors,
            set(refs),
            ["L2"],
        )
    assert not grounding.role_problem(
        "An auditor with a designated staff mentor.", auditors, {"L2"}, ["L2"]
    )
    auditors["L1"]["child"] = "Staff"
    assert not grounding.role_problem(
        "An auditor mentored by a staff member.", auditors, {"L2"}, ["L2"]
    )
    auditors["L2"]["matched_child_rows"] = 1
    assert not roles.role_links(auditors)


@pytest.mark.parametrize("accept", [True, False])
def test_disputed_outgoing_assignment_gets_a_fresh_binary_review(
    auditors: Row, monkeypatch: pytest.MonkeyPatch, accept: bool
) -> None:
    auditors.pop("L0")
    auditors["L1"]["reference"] = "AuditorID"
    auditors["L2"] = dict(
        child="Auditors",
        reference="FieldMentorId",
        parent="Staff",
        target="StaffId",
        child_rows=2,
        matched_child_rows=2,
        null_child_keys=0,
    )
    calls = []
    author = review.Author()
    bad = review.Definition(
        text="An auditor who schedules inspections.", basis="inferred", refs=["L1"]
    )
    verdict = review.Verdict(
        decision="accept", basis="inferred", refs=[], text="", issue=""
    )

    def ask(data: Row, *, review: bool) -> Row:
        calls.append(data)
        if not review:
            return {"T": bad}
        if data.get("verify") and not accept:
            return {"T": verdict.model_copy(update=dict(decision="withhold"))}
        return {"T": verdict}

    monkeypatch.setattr(author, "ask", ask)
    item = review.describe(author, dict(slots={"T": "Auditors"}, evidence=auditors))[
        "T"
    ]
    _, first, retry = calls
    assert first["conflicts"]["T"]
    assert retry["verify"] and not retry["conflicts"]
    assert retry["draft"]["T"]["text"] == "One auditor with an assigned field mentor."
    if accept:
        assert item["status"] == "reviewed" and item["refs"] == ["T", "L2"]
    else:
        assert item["status"] == "withheld" and not item["text"]
    for label in ("MentoredBy", "ReviewedById", "Staff_Id", "Field<mentor>Id"):
        auditors["L2"]["reference"] = label
        hint = roles.row_alternative(auditors, {})
        assert not hint or "assigned" not in hint["text"]


def test_named_role_cannot_assign_work_to_a_third_party(auditors: Row) -> None:
    assert grounding.role_problem(
        "An auditor who reviews inspections arranged by interns.",
        auditors,
        {"L1"},
        ["L1"],
    )
    auditors["D0"] = dict(
        path=[
            ("Inspections", "supervisor", "Managers", "id"),
            ("Inspections", "reviewedBy", "Auditors", "id"),
        ]
    )
    assert grounding.role_problem(
        "An auditor responsible for managers' inspections.", auditors, {"L1"}, ["L1"]
    )
    assert not grounding.role_problem(
        "An auditor who reviews inspections.", auditors, {"L1"}, ["L1"]
    )


@pytest.mark.parametrize(
    "text",
    [
        "An auditor referenced by inspections through ReviewedBy.",
        "An auditor selected via ReviewedBy.",
        "An auditor linked from inspections.",
    ],
)
def test_key_mechanics_do_not_explain_a_named_function(
    auditors: Row, text: str
) -> None:
    assert "function" in grounding.role_problem(text, auditors, {"L1"}, ["L1"])
    assert not grounding.role_problem(
        "An auditor responsible for reviewing inspections.", auditors, {"L1"}, ["L1"]
    )


def test_unsupported_reviewer_action_is_rechecked(
    auditors: Row, monkeypatch: pytest.MonkeyPatch
) -> None:
    author = review.Author()
    draft = review.Definition(
        text="An auditor who reviews inspections.", basis="inferred", refs=["L1"]
    )
    replacement = review.Verdict(
        decision="revise",
        text="An auditor reviewing inspections scheduled by trainees.",
        issue="Explain the role.",
        basis="inferred",
        refs=["L1"],
    )

    def ask(data: Row, *, review: bool) -> Row:
        return {"T": replacement if review else draft}

    monkeypatch.setattr(author, "ask", ask)
    result = review.describe(author, dict(slots={"T": "Auditors"}, evidence=auditors))
    assert result["T"]["status"] == "withheld"
    assert "unsupported actor" in result["T"]["issue"]
    assert author.usage["blocked_revisions"] == 2


@pytest.mark.parametrize(
    "changes",
    [
        dict(view_link=True),
        dict(reference="ref"),
        dict(reference="use <markup>"),
        dict(bridge_peer={"parent": "Teams"}),
        dict(matched_child_rows=5),
        dict(parents_without_children=1),
    ],
)
def test_named_roles_need_one_complete_base_path(auditors: Row, changes: Row) -> None:
    auditors["L1"].update(changes)
    assert not roles.role_links(auditors)


@pytest.mark.parametrize("cited", [True, False])
def test_grouping_is_redrafted_with_business_evidence_and_reviewed(
    auditors: Row, monkeypatch: pytest.MonkeyPatch, cited: bool
) -> None:
    calls = []
    author = review.Author()
    accepted = review.Verdict(
        decision="accept", text="", issue="", basis="inferred", refs=[]
    )
    first = review.Definition(
        text="One auditor grouping related inspection records.",
        basis="inferred",
        refs=["L1"],
    )
    second = review.Definition(
        text="An auditor responsible for reviewing inspections.",
        basis="inferred",
        refs=["L1" if cited else "L0"],
    )

    def ask(data: Row, *, review: bool) -> Row:
        calls.append(data)
        if review:
            return {"T": accepted}
        return {"T": second if "issues" in data else first}

    monkeypatch.setattr(author, "ask", ask)
    result = review.describe(author, dict(slots={"T": "Auditors"}, evidence=auditors))
    draft, check, retry, final = calls
    assert "suggestions" not in draft and "suggestions" not in retry
    assert all(c["scope"]["role_links"] == ["L1"] for c in calls)
    assert "T" in check["conflicts"]
    assert final["draft"]["T"] == second.model_dump()
    if cited:
        assert result["T"]["text"] == second.text
        assert result["T"]["refs"] == ["T", "L1"]
    else:
        assert "cite" in final["conflicts"]["T"]
        assert result["T"]["status"] == "withheld"


def test_use_a_supported_business_role_instead_of_a_catalog_label(
    parcels: Path,
) -> None:
    facts = _read(parcels)["Zone"]
    scope = grounding.context(facts)
    role = roles.row_alternative(facts, scope)
    assert role and role["text"] == "One zone category used to classify parcel records."
    assert "D0.1" in role["refs"]
    vague = review.Definition(text="A zone in the catalog.", refs=[], basis="inferred")
    assert review._problem("T", vague, facts, scope)
    assert not review._problem(
        "T", review.Definition(**role, basis="inferred"), facts, scope
    )
    assert not roles.restates_label("A zone in the catalog.", {"T": facts["T"]}, {})
    assert not roles.restates_label("A zone grouping parcels.", facts, scope)


@pytest.mark.parametrize(
    "draft",
    [
        "A zone record in the database, each row representing one zone.",
        "Each row represents a single zone in this table.",
        "One zone entry per zone.",
    ],
)
def test_repeating_the_row_grain_adds_no_role(parcels: Path, draft: str) -> None:
    facts = _read(parcels)["Zone"]
    scope = grounding.context(facts)
    assert roles.restates_label(draft, facts, scope)
    assert not roles.restates_label(draft, {"T": facts["T"]}, {})
    richer = "Each row represents a single zone for routing parcels."
    assert not roles.restates_label(richer, facts, scope)


def test_classified_price_belongs_to_the_independent_record(parcels: Path) -> None:
    facts = _read(parcels)["Parcel"]
    facts["L5"] = dict(
        child="Transfer", parent="Parcel", parents_without_children=1, null_child_keys=0
    )
    facts["V5"] = dict(via="L5", measure="asking_price")
    facts["C3"] = dict(
        field="asking_price",
        coverage="full",
        rows=4,
        nulls=0,
        blanks=0,
        measure=dict(role="price", side="parent record", comparisons=["V5"]),
    )
    hint = roles.guidance("T", facts)
    assert hint and "listed with its asking price" in hint["text"]
    assert "C3" in hint["refs"]
    assert not review._problem(
        "T",
        review.Definition(**hint, basis="inferred"),
        facts,
        grounding.context(facts),
    )
    facts["L5"]["parents_without_children"] = 0
    assert (
        roles.guidance("T", facts)["text"]
        == "One parcel record classified by zone and land use."
    )


def test_late_role_evidence_moves_into_one_bounded_batch(
    parcels: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts = _read(parcels)["Parcel"]
    facts["L7"] = dict(
        child="Lease", parent="Parcel", parents_without_children=1, null_child_keys=0
    )
    facts["V7"] = dict(via="L7", measure="offer_price")
    for idx in range(3, 16):
        facts[f"C{idx}"] = dict(field=f"field_{idx}", coverage="skipped")
    facts["C16"] = dict(
        field="offer_price",
        coverage="full",
        nulls=0,
        blanks=0,
        rows=4,
        measure=dict(role="price", side="parent record", comparisons=["V7"]),
    )
    slots = {"T": "", **{s: v["field"] for s, v in facts.items() if s.startswith("C")}}
    batches = []

    def capture(author: review.Author, selected: Row, subset: Row, scope: Row) -> Row:
        batches.append((selected, subset))
        return {}

    monkeypatch.setattr(review, "_batch", capture)
    review.describe(review.Author(), dict(slots=slots, evidence=facts))
    assert "T" in batches[0][0] and "C16" in batches[0][0]
    assert "V7" in batches[0][1] and all("V7" not in b for _, b in batches[1:])
    assert sorted(s for batch, _ in batches for s in batch) == sorted(slots)
    assert max(len(batch) for batch, _ in batches) <= review.MAX_FIELDS


@pytest.mark.parametrize(
    "record,field,text,ambiguous",
    [
        ("Workshops", "organizer_name", "Name of the workshop.", True),
        ("Workshops", "CoordinatorName", "The workshop's name.", True),
        ("Workshops", "CoordinatorName", "Name of the workshop coordinator.", False),
        ("Workshops", "WorkshopName", "Workshop name.", False),
        ("Workshops", "Name", "Workshop name.", False),
        ("Agencies", "billing_name", "The name of this agency.", True),
        ("Agencies", "billing_name", "Name used on the bill.", False),
    ],
)
def test_name_has_a_role_independent_of_the_record(
    record: str, field: str, text: str, ambiguous: bool
) -> None:
    facts = {"T": {"table": record}, "C0": {"field": field}}
    proposed = review.Definition(text=text, refs=[], basis="inferred")
    reason = review._problem("C0", proposed, facts, grounding.context(facts))
    assert bool(reason) == ambiguous
    if ambiguous:
        assert "whose name" in reason


@pytest.mark.parametrize("view_name", ["Active", "Visible"])
def test_checked_base_record_precedes_filtered_views(
    tmp_path: Path, view_name: str
) -> None:
    from py_ontology.documentation import provider

    path = tmp_path / "ledger.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(f"""
        CREATE TABLE Batches(code INTEGER PRIMARY KEY);
        CREATE TABLE Readings(ref INTEGER REFERENCES Batches(code), sample INTEGER);
        CREATE TABLE Adjustments(ref INTEGER);
        CREATE VIEW {view_name} AS SELECT ref FROM Readings WHERE sample < 4;
        INSERT INTO Batches VALUES(1),(2);
        INSERT INTO Readings VALUES(1,1),(1,2),(2,3),(2,4);
        INSERT INTO Adjustments VALUES(1),(2),(2);
        """)
    scope = provider.Scope.from_catalog(
        dict(
            database_name="ledger",
            fingerprint="revision",
            tables=[
                dict(
                    id=name,
                    name=name,
                    table_type=kind,
                    columns=[dict(id=name + ".key", name=field)]
                    + (
                        [dict(id="reading.sample", name="sample")]
                        if name == "Readings"
                        else []
                    ),
                )
                for name, kind, field in [
                    ("Batches", "table", "code"),
                    ("Readings", "table", "ref"),
                    ("Adjustments", "table", "ref"),
                    (view_name, "view", "ref"),
                ]
            ],
            links=[
                dict(child_id=child + ".key", parent_id="Batches.key", method=method)
                for child, method in [
                    (view_name, "verified"),
                    ("Readings", "declared"),
                    ("Adjustments", "verified"),
                ]
            ],
        )
    )
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        packets = evidence.for_scope(
            provider.SQLiteProvider(db), scope, include_examples=True
        )
    facts = pipeline._model_packet(packets["Batches"])["evidence"]
    links = {v["child"]: k for k, v in facts.items() if k.startswith("L")}
    assert facts[links[view_name]]["matched_child_rows"] == 3
    expected = dict(
        text="One batch grouping related reading records.", refs=[links["Readings"]]
    )
    assert roles.row_alternative(facts, grounding.context(facts)) == expected
    assert roles.guidance("T", facts) == expected
    assert not review._problem(
        "T",
        review.Definition(**expected, basis="inferred"),
        facts,
        grounding.context(facts),
    )
    del facts[links["Adjustments"]]
    assert roles.row_alternative(facts, grounding.context(facts)) == expected
    del facts[links["Readings"]]
    assert not roles.row_alternative(facts, grounding.context(facts))


def test_equal_evidence_does_not_select_a_record_by_sort_order() -> None:
    facts = {
        "T": dict(table="Teams", coverage="full", rows=5),
        "L0": dict(
            child="Bids",
            parent="Teams",
            max_children=3,
            parent_rows=5,
            parents_without_children=0,
        ),
        "L1": dict(
            child="Members",
            parent="Teams",
            max_children=3,
            parent_rows=5,
            parents_without_children=0,
        ),
    }
    assert not roles.row_alternative(facts, {})
    facts["L1"]["declared"] = True
    assert roles.row_alternative(facts, {}) == dict(
        text="One team grouping related member records.", refs=["L1"]
    )
    facts["L0"]["declared"] = True
    assert not roles.row_alternative(facts, {})
    facts = {
        "T": dict(table="Meetings", coverage="full", rows=5),
        "L0": dict(child="Meetings", parent="Sites", matched_child_rows=5),
        "L1": dict(child="Meetings", parent="Hosts", matched_child_rows=5),
    }
    assert not roles.row_alternative(facts, {})
    facts["L1"]["declared"] = True
    assert roles.row_alternative(facts, {}) == dict(
        text="One meeting associated with one host record.", refs=["L1"]
    )


@pytest.fixture
def sparse_parent(tmp_path: Path) -> Row:
    path = tmp_path / "roster.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE Crews(code);
        CREATE TABLE Regions(code);
        CREATE TABLE Coverage(crew, region);
        INSERT INTO Crews VALUES(1), (2);
        INSERT INTO Regions VALUES(1), (2);
        INSERT INTO Coverage VALUES(1,1), (1,2);
        """)
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        packets = evidence.collect(
            db,
            {"Crews": ["code"], "Regions": ["code"], "Coverage": ["crew", "region"]},
            [
                ("Coverage", "crew", "Crews", "code"),
                ("Coverage", "region", "Regions", "code"),
            ],
        )
    return pipeline._model_packet(packets["Crews"])["evidence"]


@pytest.mark.parametrize("verdict", ["accept", "withhold"])
def test_sparse_parent_gets_a_checked_role_only_on_retry(
    sparse_parent: Row, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    author = review.Author()
    calls = []
    text = "A crew in the catalog, serving as one endpoint of a region association."
    draft = review.Definition(text=text, basis="inferred", refs=["L0"])
    accepted = review.Verdict(
        decision="accept", text="", issue="", basis="inferred", refs=[]
    )

    def ask(data: Row, *, review: bool) -> Row:
        calls.append(data)
        if not review:
            return {"T": draft}
        return {
            "T": accepted.model_copy(update={"decision": verdict})
            if "issues" in data
            else accepted
        }

    scope = grounding.context(sparse_parent)
    assert roles.restates_label("One crew record.", sparse_parent, scope)
    assert not roles.restates_label(
        "A crew responsible for regional support.", sparse_parent, scope
    )
    monkeypatch.setattr(author, "ask", ask)
    item = review.describe(author, dict(slots={"T": ""}, evidence=sparse_parent))["T"]
    initial, check, retry = calls
    assert "suggestions" not in initial
    assert "T" in check["conflicts"]
    assert retry["verify"] and not retry["conflicts"]
    assert retry["draft"]["T"] == dict(
        text="One crew with a possibly empty set of associated region records.",
        refs=["L0"],
        basis="inferred",
    )
    if verdict == "accept":
        assert item["status"] == "reviewed" and set(item["refs"]) == {"T", "L0"}
        assert "no matches" in item["text"]
    else:
        assert item["status"] == "withheld" and not item["text"]


def test_endpoint_retry_requires_an_unambiguous_checked_set(sparse_parent: Row) -> None:
    text = "A crew acting as an endpoint in a region association."
    assert roles.restates_label(text, sparse_parent, {})
    edge = sparse_parent["L0"]
    peer = edge["bridge_peer"]
    also_view = dict(sparse_parent, L1=dict(edge, view_link=True, child="Reports"))
    assert not roles.guidance("T", also_view)
    assert roles.row_alternative(also_view, {}) == roles.row_alternative(
        sparse_parent, {}
    )
    for change in [
        dict(bridge_peer=None),
        dict(view_link=True),
        dict(max_children=1),
        dict(matched_child_rows=1),
        dict(parent_rows=3),
        dict(child="Crews"),
        dict(bridge_peer=dict(peer, parent="Crews")),
        dict(bridge_peer=dict(peer, parent="<unsafe>")),
        dict(bridge_peer=dict(peer, parent="Coverage")),
        dict(bridge_peer=dict(peer, reference=edge["reference"])),
    ]:
        facts = dict(sparse_parent, L0=dict(edge, **change))
        assert not roles.restates_label(text, facts, {})
        assert not roles.row_alternative(facts, {})
    assert not roles.row_alternative(dict(sparse_parent, L1=edge), {})
    sparse_parent["T"]["coverage"] = "sample"
    assert not roles.row_alternative(sparse_parent, {})
