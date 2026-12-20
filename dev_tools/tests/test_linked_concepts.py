# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Glossary evidence must distinguish homonyms, grains and competing derivations."""

from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from auto_ontology.dal.concepts import identity
from py_ontology.documentation import concept_review, review
from py_ontology.documentation.concepts import candidates


def _source(schema: str, name: str, kind: str = "table") -> dict:
    return dict(
        id=schema,
        schema_name=schema,
        name=name,
        table_type=kind,
        columns=[dict(id=schema + "-value", name="amount")],
    )


def _batch(table: dict, text: str, unit: str) -> dict:
    key = table["id"]
    return dict(
        table_id=key,
        proposals=[
            dict(target_id=target, stale=False, text=text, status="reviewed")
            for target in (key, key + "-value")
        ],
        evidence=dict(
            T=dict(table=table["name"]),
            C0=dict(field="amount", measure=dict(role="amount", unit=unit)),
        ),
    )


def test_same_label_different_grains_and_units() -> None:
    tables = [
        _source("quoted", "Rate.card"),
        _source("billed", "Rate.card"),
        _source("reports", 'By "period"', "view"),
    ]
    raw = dict(
        database_id="id",
        database_name="example",
        tables=tables,
        fingerprint="v1",
        links=[],
    )
    batches = [
        _batch(tables[0], "Standard price per service.", "minor units"),
        _batch(tables[1], "Final billed fee per call.", "major units"),
        _batch(tables[2], "Monthly sum of actual charges.", "major units"),
    ]
    derived = batches[2]["evidence"]
    source = dict(table_id="billed", schema="billed", table="Rate.card")
    derived["T"]["view"] = dict(status="resolved", row="One month.", sources=[source])
    ref = dict(source, column="amount", column_id="billed-value")
    derived["C0"]["lineage"] = dict(
        status="resolved", operation="sum", inputs=[ref], origins=[ref]
    )
    result = {item["anchor"]: item for item in candidates(raw, batches)}
    listed = result["quoted-value"]["payload"]
    actual = result["billed-value"]["payload"]
    monthly = result["reports-value"]["payload"]
    assert listed["unit"] != actual["unit"]
    assert listed["name"] != actual["name"]
    assert len(listed["links"]) == len(actual["links"]) == 1
    assert monthly["grain"] == "One month."
    anchor, origin = monthly["links"]
    assert anchor["role"] == "recorded_in"
    assert origin["role"] == "derived_from"
    assert origin["schema"] == "billed" and origin["column"] == "amount"
    assert origin["concept_id"] == identity("id", "billed-value")
    assert result["reports-value"]["evidence"]["operation"] == "sum"
    # An inconsistent scope, even with an otherwise valid field ID, cannot
    # license a derivation across identically named sources.
    corrupted = deepcopy(batches)
    corrupted[2]["evidence"]["C0"]["lineage"]["inputs"][0]["schema"] = "quoted"
    invalid = next(
        item for item in candidates(raw, corrupted) if item["anchor"] == "reports-value"
    )
    assert invalid["status"] == "unresolved"
    assert len(invalid["payload"]["links"]) == 1


def test_link_review_binds_checked_arithmetic_to_stable_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tables = [
        _source("samples", "Mass"),
        _source("rules", "Loss"),
        _source("reports", "Remaining", "view"),
    ]
    raw = dict(
        database_id="id",
        database_name="example",
        tables=tables,
        fingerprint="v1",
        links=[],
    )
    batch = _batch(tables[-1], "Mass after loss.", "unknown")
    facts = batch["evidence"]
    sources = [
        dict(schema=t["schema_name"], table=t["name"], table_id=t["id"])
        for t in tables[:2]
    ]
    mass, loss = [
        dict(s, column="amount", column_id=s["table_id"] + "-value") for s in sources
    ]
    join = "inner join on Mass.kind = Loss.kind"
    facts["T"]["view"] = dict(
        status="resolved",
        row="One sample joined with a loss rule.",
        grain="join",
        sources=sources,
        key_join_source="Mass",
        joins=[join],
        private="unshared",
    )
    expression = "Mass.amount × (1 − Loss.amount)"
    facts["C0"]["lineage"] = dict(
        status="resolved",
        operation="calculation",
        expression=expression,
        inputs=[mass, loss],
        scales=[dict(input=loss, unit="fraction"), dict(input={}, unit="unshared")],
        sql="unshared",
    )
    author = review.Author()
    ask = Mock(
        return_value=dict(
            G0=SimpleNamespace(decision="accept"),
            G1=SimpleNamespace(decision="withhold"),
        )
    )
    checkpoint = Mock()
    monkeypatch.setattr(author, "ask", ask)
    monkeypatch.setattr(concept_review.docs, "record_concept_check", checkpoint)

    drafts = candidates(raw, [batch])
    concept_review.verify(author, "run", drafts, [batch])
    packet = ask.call_args.args[0]
    assert packet["row_context"] == dict(
        grain="join", key_join_source="Mass", joins=[join]
    )
    assert "expression" not in packet["evidence"]["G0"]
    field = packet["evidence"]["G1"]
    assert field["expression"] == expression
    assert field["scales"] == [
        dict(input=dict(schema="rules", table="Loss", column="amount"), unit="fraction")
    ]
    assert all(
        key not in json.dumps(packet)
        for key in ("unshared", "column_id", "table_id", "concept_id")
    )
    assert [d["status"] for d in drafts] == ["reviewed", "unresolved"]

    # A different catalog order must reuse decisions for the same physical slots.
    _, _, digest, votes, _ = checkpoint.call_args.args
    facts["_concept_checks"] = {digest: votes}
    facts["T"]["view"]["sources"].reverse()
    drafts = candidates(raw, [batch])[::-1]
    concept_review.verify(author, "run", drafts, [batch])
    assert [d["status"] for d in drafts] == ["unresolved", "reviewed"]
    ask.assert_called_once()
    checkpoint.assert_called_once()
    assert author.usage["concept_rejections"] == 1
    assert not author.usage["concept_unavailable"]

    # A changed operand scale invalidates that checkpoint, even with identical prose.
    facts["C0"]["lineage"]["scales"][0]["unit"] = "percentage points"
    concept_review.verify(author, "run", candidates(raw, [batch]), [batch])
    assert ask.call_count == 2
    assert checkpoint.call_args.args[2] != digest


@pytest.mark.parametrize(
    "failure,counter",
    [
        (ValueError("private provider error"), "concept_unavailable"),
        (review.BudgetExceeded(), "budget_gaps"),
    ],
)
def test_link_review_failures_are_not_negative_votes(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, counter: str
) -> None:
    source, report = _source("data", "Observations"), _source("report", "Daily", "view")
    raw = dict(
        database_id="id",
        database_name="example",
        tables=[source, report],
        fingerprint="v1",
        links=[],
    )
    batch = _batch(report, "Daily observations.", "unknown")
    batch["evidence"]["T"]["view"] = dict(
        status="resolved",
        sources=[dict(schema="data", table="Observations", table_id="data")],
    )
    author = review.Author()
    ask, checkpoint = Mock(side_effect=failure), Mock()
    monkeypatch.setattr(author, "ask", ask)
    monkeypatch.setattr(concept_review.docs, "record_concept_check", checkpoint)
    drafts = candidates(raw, [batch])
    concept_review.verify(author, "run", drafts, [batch])
    assert all(item["status"] == "unresolved" for item in drafts)
    assert "private provider error" not in json.dumps(drafts)
    _, _, digest, votes, costs = checkpoint.call_args.args
    assert votes == [False] and costs == {counter: 1}
    batch["evidence"]["_concept_checks"] = {digest: votes}
    concept_review.verify(author, "run", candidates(raw, [batch]), [batch])
    ask.assert_called_once()
    assert author.usage == costs


def test_assignment_evidence_follows_only_the_cited_outgoing_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    team = _source("teams", "Teams")
    team["columns"][0]["name"] = "LeadId"
    staff = _source("staff", "Staff")
    staff["columns"][0]["name"] = "StaffId"
    raw = dict(
        database_id="example",
        database_name="example",
        tables=[team, staff],
        fingerprint="revision",
        links=[
            dict(child_id="teams-value", parent_id="staff-value", method="declared")
        ],
    )
    batch = _batch(team, "One team with an assigned lead.", "unknown")
    batch["proposals"][0]["refs"] = ["T", "L0"]
    facts = batch["evidence"]
    facts["T"].update(coverage="full", rows=7)
    facts["C0"] = dict(field="LeadId")
    facts["L0"] = dict(
        child="Teams",
        reference="LeadId",
        parent="Staff",
        target="StaffId",
        child_rows=7,
        matched_child_rows=7,
        null_child_keys=0,
        null_parent_keys=0,
        duplicate_parent_keys=0,
        orphan_rows=0,
        parents_without_children=3,
        private="never copy",
    )
    facts["L1"] = dict(
        child="Projects",
        reference="TeamId",
        parent="Teams",
        target="TeamId",
        child_rows=15,
        matched_child_rows=15,
        parent_rows=7,
        parents_without_children=0,
    )
    author = review.Author()
    model = Mock()
    model.invoke.return_value = SimpleNamespace(
        content='{"G0":false,"G1":true}', usage_metadata={}
    )
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    checkpoint = Mock()
    monkeypatch.setattr(concept_review.docs, "record_concept_check", checkpoint)
    drafts = candidates(raw, [batch])
    concept_review.verify(author, "run", drafts, [batch])
    system, message = model.invoke.call_args.args[0]
    assert "matched child counts" in system.content
    assert "never copy" not in message.content
    sent = json.loads(message.content)["evidence"]
    assert sent["G0"]["assignment"] == dict(
        via="LeadId",
        role_from_name="lead",
        child_rows=7,
        matched_child_rows=7,
        null_child_keys=0,
        unique_parent_key=True,
    )
    assert "assignment" not in sent["G1"]
    assert drafts[0]["status"] == "unresolved"
    assert drafts[1]["status"] == "reviewed"
    _, _, key, votes, _ = checkpoint.call_args.args
    facts["_concept_checks"] = {key: votes}
    again = candidates(raw, [batch])
    concept_review.verify(author, "run", again, [batch])
    model.invoke.assert_called_once()
    assert again[0]["status"] == "unresolved"

    for changes in [
        dict(target="OtherId"),
        dict(reference="DifferentRoleId"),
        dict(view_link=True),
        dict(matched_child_rows=6),
        dict(null_child_keys=1),
        dict(orphan_rows=1),
        dict(duplicate_parent_keys=1),
    ]:
        changed = deepcopy(batch)
        changed["evidence"]["L0"].update(changes)
        assert "assignment" not in candidates(raw, [changed])[0]["evidence"]
    batch["proposals"][0]["refs"] = ["T"]
    fresh = candidates(raw, [batch])
    assert "assignment" not in fresh[0]["evidence"]
    concept_review.verify(author, "run", fresh, [batch])
    assert model.invoke.call_count == 2 and checkpoint.call_args.args[2] != key
    batch["proposals"][0].update(
        refs=["T", "L0"], text="One team with an assigned treasurer."
    )
    swapped = candidates(raw, [batch])[0]
    assert swapped["status"] == "unresolved"
    assert "does not match" in swapped["evidence"]["warnings"][0]
    concept_review.verify(author, "run", [swapped], [batch])
    assert model.invoke.call_count == 2
