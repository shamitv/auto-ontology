# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Independent schemas for dictionary scope and population checks."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import _snapshot, evidence, grounding, pipeline, review

Row = dict[str, Any]


def test_exception_context_survives_batching_and_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fields = {f"C{i}": f"label_{i}" for i in range(review.MAX_FIELDS)}
    facts: Row = {
        "T": {"table": "site"},
        **{
            key: dict(field=name, rows=40, nulls=0, blanks=0, coverage="full")
            for key, name in fields.items()
        },
        "L1": dict(
            parent="site",
            child="site",
            reference="manager",
            target="key",
            parents_without_children=12,
            null_child_keys=3,
        ),
        "L2": dict(
            parent="district",
            child="site",
            reference="area",
            target="key",
            parents_without_children=7,
            null_child_keys=0,
        ),
    }
    last = list(fields)[-1]
    facts[last].update(nulls=2, all_value_counts=[["private example", 38]])
    facts["C1"].update(withheld="restricted field", coverage="skipped")
    facts["C2"].update(coverage="sample")
    calls = []

    def ask(data: Row, *, review: bool) -> Row:
        calls.append(data)
        from py_ontology.documentation.review import Definition, Verdict

        if review:
            return {
                key: Verdict(
                    text="", basis="inferred", refs=[], decision="accept", issue=""
                )
                for key in data["slots"]
            }
        return {
            key: Definition(
                text="A site record.",
                basis="inferred",
                refs=[last] if key == "T" and len(calls) == 1 else [],
            )
            for key in data["slots"]
        }

    author = review.Author()
    monkeypatch.setattr(author, "ask", ask)
    out = review.describe(author, {"slots": {"T": "", **fields}, "evidence": facts})
    assert len(calls) == 6 and out["T"]["refs"] == ["T", "L1"]
    assert "no incoming reference from site.manager" in out["T"]["text"]
    assert "no value" in out[last]["text"] and out[last]["refs"] == [last]
    assert author.usage["observations"] == 2
    assert last not in calls[0]["evidence"] and "private example" not in str(calls[0])
    assert list(calls[2]["slots"]) == ["T"]
    for request in calls:
        assert request["scope"] == dict(
            missing_values=[fields[last]],
            unknown_presence=["label_1", "label_2"],
            parents_without_children=["L1"],
            nullable_references=["L1"],
        )
    assert (
        grounding.presence({"coverage": "full", "rows": 0, "nulls": 0, "blanks": 0})
        == "unknown"
    )
    assert grounding.presence({"coverage": "sample", "blanks": 1}) == "missing"


@pytest.mark.parametrize(
    ("slot", "statement", "invalid"),
    [
        ("T", "A facility with a safety inspection.", True),
        ("T", "One record per facility with a contact number.", True),
        ("T", "Each facility participating in audits.", True),
        ("T", "A facility in the regional registry.", False),
        ("C0", "Each location carries an inspection.", True),
        ("C1", "A contact number for the facility.", False),
        ("C1", "A contact number populated on all rows.", True),
        ("C2", "The facility each audit belongs to.", True),
        ("C2", "Registration identifier of the facility.", False),
    ],
)
def test_optional_roles_do_not_define_membership(
    slot: str, statement: str, invalid: bool
) -> None:
    evidence = {
        "T": dict(table="Facility"),
        "C0": dict(
            field="SafetyInspection", coverage="full", rows=13, nulls=1, blanks=0
        ),
        "C1": dict(field="contact_number", coverage="skipped", withheld="restricted"),
        "C2": dict(field="registry", coverage="full", rows=13, nulls=0, blanks=0),
        "L0": dict(
            child="Audit",
            parent="Facility",
            reference="building",
            target="registry",
            parents_without_children=4,
            null_child_keys=0,
        ),
    }
    problem = grounding.population_problem(
        slot, statement, evidence, grounding.context(evidence)
    )
    assert bool(problem) == invalid


def test_unverified_role_in_reviewer_replacement_requires_a_new_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    f = {
        "T": {"table": "citizen"},
        "C0": {"field": "middle_name", "coverage": "skipped"},
    }
    draft = review.Definition(
        text="A person in the registry.", basis="inferred", refs=[]
    )
    rewrite = review.Verdict(
        text="One citizen with a middle name.",
        basis="inferred",
        refs=[],
        decision="revise",
        issue="Added detail",
    )
    accept = review.Verdict(
        text="", basis="inferred", refs=[], decision="accept", issue=""
    )
    results = iter((draft, rewrite, draft, accept))
    author = review.Author()
    monkeypatch.setattr(author, "ask", lambda *a, **kw: {"T": next(results)})
    out = review.describe(author, {"slots": {"T": ""}, "evidence": f})
    assert out["T"]["text"] == draft.text
    assert author.usage["accept"] == 1
    assert author.usage["changed"] == 0
    assert author.usage["blocked_revisions"] == author.usage["retried_slots"] == 1


def test_observed_labels_cannot_prove_domain_restrictions() -> None:
    facts = {
        "T": {"table": "sites"},
        "C0": dict(field="district", rows=20, coverage="full", nulls=0, blanks=0),
    }
    for statement in (
        "A district from a fixed list.",
        "An unrestricted label with no fixed vocabulary.",
        "The mandatory district.",
        "The district is required.",
        "A non-null district identifier.",
    ):
        proposal = review.Definition(text=statement, basis="inferred", refs=[])
        assert "policy" in review._problem(
            "C0", proposal, facts, grounding.context(facts)
        )


@pytest.mark.parametrize(
    "statement",
    [
        "A case type covering maintenance, financing and transport.",
        "Case types span maintenance and insurance.",
        "An incident, including unrecorded subtypes.",
        "The case owner, such as “Example Corp”.",
        "Used to classify both orders and leases.",
    ],
)
def test_distribution_does_not_certify_a_taxonomy(statement: str) -> None:
    evidence = {
        "T": {"table": "case_type"},
        "D7.0": {"group": "category.value", "counts": [["repair", 15], ["return", 1]]},
    }
    unsupported = review.Definition(text=statement, basis="inferred", refs=["D7.0"])
    assert review._problem("T", unsupported, evidence, grounding.context(evidence))
    assert not grounding.category_problem(
        "T", "A category used to classify service requests.", evidence, set()
    )
    assert not grounding.category_problem(
        "T", "The requester's category.", evidence, set()
    )
    assert "quoted" in grounding.category_problem(
        "T", "A code labelled 'ABC'.", {}, set()
    )


def test_distribution_applies_to_the_label_and_reference_only() -> None:
    facts = {
        "T": dict(table="Request"),
        "C1": dict(field="status"),
        "C2": dict(field="timing"),
        "L1": dict(child="Request", reference="status", parent="State", target="key"),
        "D1": dict(group="State.name", via="L1"),
    }
    claim = "The timestamp covers both date and time."
    assert not grounding.category_problem("C2", claim, facts, set())
    assert grounding.category_problem("C1", claim, facts, set())
    assert grounding.category_problem("C2", claim, facts, {"D1"})


def test_a_cited_list_in_a_revision_requires_fresh_adjudication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draft = review.Definition(text="A type of request.", basis="inferred", refs=["D1"])
    revision = review.Verdict(
        text="Types include returns and disputes.",
        basis="inferred",
        refs=["D1"],
        decision="revise",
        issue="Added coverage",
    )
    author = review.Author()
    results = iter((draft, revision, draft, revision))
    monkeypatch.setattr(author, "ask", lambda *a, **kw: {"T": next(results)})
    assert (
        review.describe(
            author,
            {
                "slots": {"T": ""},
                "evidence": {
                    "T": {"table": "request_kind"},
                    "D1": {"category_count": 4},
                },
            },
        )["T"]["status"]
        == "withheld"
    )


@pytest.mark.parametrize(
    ("text", "refs", "invalid"),
    [
        ("A reference number recorded at dispatch.", [], False),
        ("The code links to an operator.", ["L0"], True),
        ("The item that shipments and schedules reference.", ["L0"], True),
        ("The value that the reference identifies.", [], False),
        ("The code refers to an operator.", ["D0"], True),
        ("Points to an operator.", ["L1"], False),
        ("Points to a customer.", ["L1"], True),
        ("Points to an operator and links to a customer.", ["L1"], True),
        ("The field references another dispatch.", ["L2"], True),
        ("The field references another shipment.", ["L2"], False),
        ("The amount of the insured lump sum.", [], False),
        ("The score is calculated as the sum of all weights.", ["R0"], True),
        ("An identifier assigned to a shipment.", ["R0"], True),
        ("The identifier matches another field.", ["V0"], True),
        ("The identifier matches another field.", [], True),
        ("The identifier equals the sale price.", ["V1"], True),
    ],
)
def test_direct_claim_needs_the_local_endpoint(
    text: str, refs: list[str], invalid: bool
) -> None:
    facts = {
        "T": dict(table="Shipment"),
        "C0": dict(field="code"),
        "L0": dict(
            child="Shipment", parent="Operator", reference="handler", target="code"
        ),
        "L1": dict(
            child="Shipment", parent="Operator", reference="code", target="number"
        ),
        "L2": dict(
            child="Shipment", parent="Shipment", reference="code", target="number"
        ),
        "D0": dict(group="Operator.label"),
        "V0": dict(measure="code", status="contradicted"),
        "V1": dict(measure="code", status="snapshot_consistent"),
        "R0": dict(
            parent_table="Operator",
            child_table="Shipment",
            parent_measure="code",
            alternatives=[dict(factors=["weight"])],
        ),
    }
    assert bool(grounding.binding_problem("C0", text, facts, set(refs))) == invalid


@pytest.mark.parametrize(
    ("name", "noun"),
    [
        ("WorkOrders", "work order"),
        ("branches", "branch"),
        ("deliveries", "delivery"),
        ("shipments", "shipment"),
    ],
)
def test_plural_table_does_not_imply_participation(name: str, noun: str) -> None:
    facts = {
        "T": dict(table="Sites"),
        "L0": dict(
            child=name,
            reference="site_id",
            parent="Sites",
            target="number",
            parents_without_children=1,
            null_child_keys=0,
        ),
    }
    assert grounding.population_problem(
        "T", f"A site with a {noun}.", facts, grounding.context(facts)
    )


def test_observation_belongs_to_the_right_grain() -> None:
    facts = {
        "T": dict(table="Meter"),
        "C0": dict(field="reading"),
        "C1": dict(field="charge"),
        "L0": dict(
            child="Sample",
            parent="Meter",
            reference="meter_no",
            target="number",
            parents_without_children=1,
            null_child_keys=0,
        ),
        "V0.0": dict(
            measure="reading",
            via="L0",
            coverage_complete=True,
            status="snapshot_consistent",
            matched=15,
            compared=15,
        ),
        "R1": dict(parent_table="Meter", parent_measure="charge", status="ambiguous"),
    }
    note, keys = grounding.observation("C0", facts)
    assert "Sample.reading" in note and "linked rows" in note and keys == ["V0.0", "L0"]
    assert grounding.observation("C1", facts)[1] == ["R1"]
    for slot in ["C0", "C1"]:
        facts[slot]["withheld"] = "minimum support"
        assert grounding.observation(slot, facts) == ("", [])
        del facts[slot]["withheld"]
    facts["V0.0"]["coverage_complete"] = False
    assert grounding.observation("C0", facts) == ("", [])
    facts["L0"]["child"] = "<arbitrary text>"
    assert grounding.observation("T", facts) == ("", [])
    facts["T"]["table"] = "Sample"
    assert grounding.observation("C1", facts) == ("", [])


def test_no_missingness_note_for_omissions_or_samples() -> None:
    f = {
        "T": {"table": "obs"},
        "C0": dict(field="note", rows=12, coverage="sample", nulls=12, blanks=0),
    }
    assert grounding.observation("C0", f) == ("", [])
    f["C0"]["coverage"] = "full"
    assert "empty throughout" in grounding.observation("C0", f)[0]
    f["C0"]["withheld"] = "private"
    assert grounding.observation("C0", f) == ("", [])


def test_blank_text_among_numbers_breaks_completeness() -> None:
    facts = dict(coverage="full", rows=11)
    _snapshot._profile(facts, [1] * 10 + ["  "], examples=False, dates=False)
    assert facts["mixed_storage"] and facts["blanks"] == 1
    assert grounding.presence(facts) == "missing"


def test_measured_qualifications_disappear_after_the_data_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the real collector, projection and renderer with the same model roles."""
    path = tmp_path / "data.db"
    fields = {
        "Gauge": ["serial", "limit_value", "mark"],
        "Reading": ["gauge_ref", "limit_value"],
    }
    links = [("Reading", "gauge_ref", "Gauge", "serial")]
    roles = {
        "T": "A gauge at a monitoring site.",
        "C0": "Serial number assigned to the gauge.",
        "C1": "The limit recorded for the gauge.",
        "C2": "The physical marking on the gauge.",
    }

    def ask(data: Row, *, review: bool) -> Row:
        from py_ontology.documentation.review import Definition, Verdict

        return {
            slot: Verdict(
                text="", decision="accept", basis="inferred", refs=[], issue=""
            )
            if review
            else Definition(text=roles[slot], basis="inferred", refs=[])
            for slot in data["slots"]
        }

    def generate() -> Row:
        author = review.Author()
        monkeypatch.setattr(author, "ask", ask)
        with closing(SQLiteDatabase(str(path), read_only=True)) as source:
            packet = evidence.collect(source, fields, links)["Gauge"]
        return review.describe(author, pipeline._model_packet(packet))

    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE Gauge(serial, limit_value, mark);
            CREATE TABLE Reading(gauge_ref, limit_value);
        """)
        db.executemany(
            "INSERT INTO Gauge VALUES (?, ?, ?)",
            [(i, i * 2, "private" if i else None) for i in range(15)],
        )
        db.execute(
            "INSERT INTO Reading SELECT serial, limit_value FROM Gauge WHERE serial>0"
        )

    first = generate()
    assert "Reading.gauge_ref" in first["T"]["text"]
    assert "Reading.limit_value" in first["C1"]["text"]
    assert "no value" in first["C2"]["text"]
    assert all("private" not in d["text"] for d in first.values())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO Reading VALUES (0, 42)")
        db.execute("UPDATE Gauge SET mark='private' WHERE mark IS NULL")
    assert {key: value["text"] for key, value in generate().items()} == roles


@pytest.mark.parametrize(
    ("text", "reject"),
    [
        ("A commercial vehicle.", True),
        ("A vehicle in the fleet.", False),
        ("One individual vehicle registered with the fleet.", False),
        ("An asset in the fleet.", False),
    ],
)
def test_mixed_groups_do_not_prove_a_subtype(text: str, reject: bool) -> None:
    facts = {
        "T": dict(table="Vehicles"),
        "D0": dict(group="Role.name", category_count=3),
    }
    assert bool(grounding.category_problem("T", text, facts, set())) == reject
    facts["T"]["table"] = "CommercialVehicles"
    assert not grounding.category_problem("T", "A commercial vehicle.", facts, set())
    facts["D0"]["category_count"] = 1
    assert not grounding.category_problem("T", text, facts, set())


def test_mixed_child_roles_do_not_establish_a_domain_or_parent_specialty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "archive.db"
    fields = {
        "Folder": ["code", "AgentId"],
        "Document": ["folder", "kind", "serial"],
        "Kind": ["code", "name"],
        "Agent": ["AgentId"],
    }
    links = [
        ("Document", "folder", "Folder", "code"),
        ("Document", "kind", "Kind", "code"),
        ("Folder", "AgentId", "Agent", "AgentId"),
    ]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE Agent(AgentId);
            INSERT INTO Agent VALUES(1);
            CREATE TABLE Folder(code,AgentId);
            INSERT INTO Folder VALUES(1,1),(2,1);
            CREATE TABLE Kind(code,name);
            INSERT INTO Kind VALUES(1,'case'),(2,'survey');
            CREATE TABLE Document(folder,kind,serial);
            INSERT INTO Document VALUES(1,1,101),(1,2,102),(2,2,103);
        """)
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        packet = evidence.collect(source, fields, links, include_examples=True)[
            "Folder"
        ]
    facts = pipeline._model_packet(packet)["evidence"]
    claims = {
        "T": "A folder in the legal archive, grouping documents.",
        "C1": "Identifier linking the folder to its reviewing agent.",
    }
    # A generic collection is compatible with heterogeneous documents.
    assert not grounding.category_problem(
        "T", "A folder in the archive grouping documents.", facts, set()
    )
    assert not grounding.category_problem(
        "C1", "Identifier of the agent linked to the folder.", facts, set()
    )
    for key, text in claims.items():
        assert grounding.category_problem(key, text, facts, set())

    def ask(data: Row, *, review: bool) -> Row:
        from py_ontology.documentation.review import Definition, Verdict

        if review:
            return {
                key: Verdict(
                    decision="accept", basis="inferred", refs=[], issue="", text=""
                )
                for key in data["slots"]
            }
        return {
            key: Definition(text=claims[key], basis="inferred", refs=[])
            for key in data["slots"]
        }

    author = review.Author()
    monkeypatch.setattr(author, "ask", ask)
    result = review.describe(
        author, {"slots": {"T": "", "C1": "AgentId"}, "evidence": facts}
    )
    assert author.usage["local_accepted"] == 2
    assert "document" in result["T"]["text"].lower()
    assert "legal" not in result["T"]["text"]
    assert result["C1"]["text"] == "Identifier of the associated Agent record."
    assert facts[result["C1"]["refs"][-1]]["parent"] == "Agent"

    # Preserve a qualifier explicitly present in the reference. A
    # partial path or a bridge also falls outside this check.
    ref = next(
        v for k, v in facts.items() if k.startswith("L") and v["child"] == "Folder"
    )
    ref["view_link"] = True
    assert grounding.reference_guidance("C1", facts) is None
    del ref["view_link"]
    child = next(
        v for k, v in facts.items() if k.startswith("L") and v["parent"] == "Folder"
    )
    for label in ("bridge_peer", "view_link"):
        child[label] = True
        assert not grounding.category_problem("T", claims["T"], facts, set())
        del child[label]
    ref["reference"] = facts["C1"]["field"] = "ReviewingAgentId"
    assert not grounding.category_problem("C1", claims["C1"], facts, set())
    group = next(v for k, v in facts.items() if k.startswith("D"))
    group["distinct_records"] -= 1
    assert not grounding.category_problem("T", claims["T"], facts, set())
    group["distinct_records"] += 1
    group["overlapping_groups"] = False
    assert not grounding.category_problem("T", claims["T"], facts, set())


def test_shared_measure_does_not_imply_activity() -> None:
    facts = {
        "T": dict(table="Meter"),
        "C1": dict(field="limit_value"),
        "L0": dict(parent="Meter", child="Reading", parents_without_children=2),
        "V0": dict(measure="limit_value", via="L0"),
    }
    assert grounding.binding_problem("C1", "Limit reached in a reading.", facts, set())
    assert not grounding.binding_problem("C1", "The meter's limit.", facts, set())
    assert not grounding.binding_problem(
        "C1", "Limit recorded for the meter.", facts, set()
    )
    facts["T"]["table"] = "Reading"
    assert not grounding.binding_problem(
        "C1", "Limit reached in a reading.", facts, set()
    )


def test_bridge_scope_is_observed_only_on_the_parent() -> None:
    facts = {
        "T": dict(table="Region"),
        "L0": dict(
            parent="Region",
            child="Coverage",
            reference="area",
            max_children=3,
            parents_without_children=5,
            bridge_peer=dict(parent="Sensor", reference="device", target="serial"),
        ),
    }
    text, refs = grounding.observation("T", facts)
    assert (
        refs == ["L0"]
        and "multiple Sensor" in text
        and "through Coverage" in text
        and "no matches" in text
    )
    facts["L0"]["parents_without_children"] = 0
    assert "no matches" not in grounding.observation("T", facts)[0]
    facts["L0"]["bridge_peer"]["parent"] = "<unsafe>"
    assert grounding.observation("T", facts) == ("", [])
    facts["T"]["table"] = "Coverage"
    assert grounding.observation("T", facts) == ("", [])


def test_indirect_groups_do_not_classify_a_lookup_population(tmp_path: Path) -> None:
    path = tmp_path / "sensors.sqlite"
    fields = {
        "Station": ["code", "label"],
        "Observation": ["station", "mode", "temperature"],
        "Mode": ["code", "description"],
    }
    links = [
        ("Observation", "station", "Station", "code"),
        ("Observation", "mode", "Mode", "code"),
    ]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
          CREATE TABLE Station(code,label);
          INSERT INTO Station VALUES(1,'north'),(2,'south');
          CREATE TABLE Mode(code,description);
          INSERT INTO Mode VALUES(1,'wet'),(2,'dry');
          CREATE TABLE Observation(station,mode,temperature);
          INSERT INTO Observation VALUES(1,1,12),(1,2,15);
        """)

    def read() -> Row:
        with closing(SQLiteDatabase(str(path), read_only=True)) as source:
            return evidence.collect(source, fields, links, include_examples=True)[
                "Station"
            ]["evidence"]

    facts = read()
    scope = grounding.context(facts)
    role = scope["lookup_role"]
    facts[role["link"]]["view_link"] = True
    assert "lookup_role" not in grounding.context(facts)
    del facts[role["link"]]["view_link"]
    # A projected subset can also omit a parent. Neither its presence nor
    # the order of the links changes the one base-table lookup.
    for missing in (0, 1):
        extra = dict(
            facts[role["link"]],
            view_link=True,
            child="Recent",
            parents_without_children=missing,
        )
        assert grounding.context({"L99": extra, **facts})["lookup_role"] == role
        extra["view_link"] = False
        assert "lookup_role" not in grounding.context({**facts, "L99": extra})
    assert "Station" in role["text"] and "Observation" in role["text"]
    assert "wet" not in str(role) and "dry" not in str(role)
    safe = review.Definition(text=role["text"], basis="inferred", refs=[role["link"]])
    assert not review._problem("T", safe, facts, scope)
    assert review._problem("T", safe.model_copy(update={"refs": []}), facts, scope)
    unsafe = safe.model_copy(update={"text": "An entry in a weather registry."})
    assert review._problem("T", unsafe, facts, scope)
    assert not review._problem(
        "C1",
        review.Definition(text="Station label.", basis="inferred", refs=[]),
        facts,
        scope,
    )
    assert not review._problem(
        "T",
        review.Definition(text="Meaning unknown.", basis="unresolved", refs=[]),
        facts,
        scope,
    )
    direct = {key: fact for key, fact in facts.items() if not key.startswith("D")}
    assert "lookup_role" not in grounding.context(direct)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO Observation VALUES(2,1,23)")
    assert "lookup_role" not in grounding.context(read())


def test_qualification_is_not_a_category_list_or_proof_of_a_link() -> None:
    facts = {
        "T": dict(table="Equipment"),
        "D0": dict(group="Kind.label", category_count=6),
    }
    text = "One item, whether or not linked to inspections."
    assert not grounding.category_problem("T", text, facts, set())
    assert "join" in grounding.binding_problem("T", text, facts, set())
    assert grounding.category_problem("T", "An item, tool or machine.", facts, set())


@pytest.mark.parametrize(
    "text",
    [
        "Completion date, null if the task is still open.",
        "Date of closure. A missing value means the case is active.",
        "Timestamp of approval, blank until approved.",
        "An absence indicates the release has not yet occurred.",
    ],
)
def test_missing_value_cannot_determine_status(text: str) -> None:
    facts = {
        "T": {"table": "Ticket"},
        "C0": dict(
            field="ClosedAt",
            coverage="full",
            rows=54,
            nulls=7,
            blanks=0,
        ),
    }
    scope = grounding.context(facts)
    proposed = review.Definition(text=text, basis="inferred", refs=[])
    assert "Missing data" in review._problem("C0", proposed, facts, scope)
    neutral = proposed.model_copy(update={"text": "Date the ticket closed."})
    assert not review._problem("C0", neutral, facts, scope)
    assert "no value" in grounding.observation("C0", facts)[0]


@pytest.mark.parametrize(
    "name, text, blocked",
    [
        ("ReturnAddress", "Street address for returns.", True),
        ("Residence", "Home address of this person.", True),
        ("OfficeAddress", "Office address of the registrar.", False),
        ("registry_street_address", "Street address of the registry.", False),
        ("return_address", "Address for returns.", False),
    ],
)
def test_restricted_fields_do_not_imply_an_address_subtype(
    name: str, text: str, blocked: bool
) -> None:
    fact = dict(field=name, withheld="restricted field", coverage="skipped")
    assert bool(grounding.field_problem(text, fact)) == blocked


@pytest.mark.parametrize("example", [False, True])
@pytest.mark.parametrize(
    "suffix,calendar",
    [
        ("", True),
        (" 00:00:00.000", True),
        ("T00:00:00.000001", False),
        ("T03:00:00", False),
        (" garbage", False),
    ],
)
def test_actual_temporal_precision_comes_from_the_values(
    suffix: str, calendar: bool, example: bool
) -> None:
    rows = [f"2024-04-{d:02}{suffix}" for d in range(1, 14)]
    profile = dict(field="FinalizedAt", coverage="full", rows=len(rows))
    _snapshot._profile(profile, rows, example, True)
    assert bool(profile.get("temporal_precision")) == calendar
    assert not grounding.field_problem("Date the case was finalized.", profile)
    for text in ("Date and time of finalization.", "Timestamp when the case closed."):
        assert bool(grounding.field_problem(text, profile)) == calendar
    assert "2024-" not in str(pipeline._summaries(profile))


def test_temporal_profile_honors_exceptions_and_detection_settings() -> None:
    values = ["2023-04-09T00:00:00"] * 15
    for rows, enabled in [
        (values, False),
        (values + ["2023-04-16T00:01:00"], True),
        (values[:2], True),
    ]:
        profile = dict(field="deadline", coverage="full", rows=len(rows))
        _snapshot._profile(profile, rows, False, enabled)
        assert "temporal_precision" not in profile
