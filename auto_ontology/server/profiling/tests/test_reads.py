# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Verify that every dashboard surface rechecks eligibility and suppresses related cells."""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s, tags
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling
from auto_ontology.ingestion_service.discovery import publication
from auto_ontology.ingestion_service.discovery.checks import Relationship
from auto_ontology.ingestion_service.tests.conftest import source as source
from auto_ontology.ingestion_service.tests.test_discovery import (
    Fixture,
    shipment_fixture,
)
from auto_ontology.ingestion_service.tests.test_segments import _fixture, _scan
from auto_ontology.server.profiling import reads


def test_profile_choice_and_history(source: PostgresDatabase) -> None:
    f = Fixture(
        source, "CREATE TABLE m AS SELECT i AS n FROM generate_series(1,20) AS i"
    )
    tid = f.tables["m"]
    initial = reads.table(tid, admin=True)
    assert initial.profile.run_id == f.profile and initial.profile.row_count == 20
    assert Decimal(initial.columns[0].statistics["numeric"]["median"]) == Decimal(
        "10.5"
    )
    source.execute("UPDATE m SET n=NULL WHERE n=20")
    updated = profiling.submit_profile([tid], mode="full", requester="operator")
    sampled = profiling.submit_profile([tid], requester="operator")
    for job in (updated, sampled):
        assert profiling.execute_profile(job) == "succeeded"
    failed = profiling.submit_profile([tid], requester="operator")
    profiling.cancel_profile(failed)
    latest = reads.table(tid, admin=True)
    assert (
        latest.profile.run_id == updated and latest.latest_attempt.status == "cancelled"
    )
    assert reads.table(tid, admin=True, run_id=sampled).profile.mode == "sampled"
    assert (
        reads.table(tid, admin=True, run_id=f.profile).profile.snapshot_at
        == initial.profile.snapshot_at
    )
    cancelled, sample, full, first = reads.history(tid, admin=True)
    assert not any(row.changes for row in (cancelled, sample, first))
    assert full.changes["previous_run_id"] == f.profile
    change = full.changes["columns"][0]
    assert change["flagged"] and change["missing_percentage_points"] == 5
    assert Decimal(change["median_delta"]) == Decimal("-0.5")
    assert reads.table(tid, admin=False).columns[0].withheld
    assert reads.history(tid, admin=False)[2].changes["columns"] == []
    with pytest.raises(LookupError):
        reads.table(f.tables["parent"], admin=True, run_id=sampled)


def test_segment_suppression_hides_complements_and_free_text(
    source: PostgresDatabase,
) -> None:
    tid, cols = _fixture(
        source,
        """
        CREATE TABLE sales AS SELECT
            CASE WHEN i=1 THEN 'rare-canary' ELSE 'other' END AS site,
            date '2025-01-01' AS at, i AS amount
        FROM generate_series(1,25) AS i
    """,
        {"site": "source", "at": "period"},
    )
    _scan(tid, cols, ["site", "at"], question="question-canary")
    admin = reads.table(tid, admin=True)
    assert len(admin.segments) == 3 and len(admin.segments[0]["groups"]) == 2
    assert "canary" not in admin.model_dump_json()
    viewer = reads.table(tid, admin=False)
    assert viewer.profile.row_count == 25
    assert all(not s["groups"] and "included_count" not in s for s in viewer.segments)
    assert "canary" not in viewer.model_dump_json()


def test_relationship_visibility_includes_both_sides(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = Fixture(source)
    tid = f.tables["child"]
    f.discover(
        Relationship(
            left=f.side("child", "x y", "amount"), right=f.side("parent", "a b")
        )
    )
    (finding,) = reads.relationships(tid, admin=True, run_id=f.profile)
    assert finding.observations["left_keys"] == ["x", "y"]
    assert finding.observations["right_keys"] == ["a", "b"]
    assert finding.observations["left"]["amounts"]["joined"] == "42.000"
    assert reads.relationships(tid, admin=False)[0].observations == {"withheld": True}
    monkeypatch.setattr(
        profiling,
        "pii_tagged_column_ids",
        lambda cols: {f.columns["parent", "a"]} & set(cols),
    )
    assert reads.relationships(tid, admin=True) == []
    assert reads.history(f.tables["parent"], admin=True)[0].status == "withheld"


def test_preview_review_and_publication(source: PostgresDatabase) -> None:
    f, check = shipment_fixture(source)
    f.discover(check)
    (winner,) = reads.hypotheses(
        admin=True,
        table_id=f.tables["updates"],
        profile_id=f.profile,
        scope="supported",
    )
    assert winner.formula["measure"] == "quantity"
    assert not reads.hypotheses(admin=True, database_id="elsewhere")
    assert reads.evidence(winner.id, admin=False).evidence == {"withheld": True}
    term = store().query_write(
        s.term.insert().values(name=str(uuid4())).returning(s.term.c.id)
    )[0]["id"]
    try:
        # An unrelated term and a term spanning both scopes must stay hidden.
        store().query_write(
            s.table__term.insert().values(term_id=term, table_id=f.tables["parent"])
        )
        assert not reads.evidence(winner.id, admin=True).terms
        store().query_write(
            s.table__term.insert().values(term_id=term, table_id=check.left.table)
        )
        assert not reads.evidence(winner.id, admin=True).terms
        store().query_write(
            s.table__term.delete().where(
                s.table__term.c.term_id == term,
                s.table__term.c.table_id == f.tables["parent"],
            )
        )
        evidence = reads.evidence(winner.id, admin=True)
        assert evidence.terms[0].id == term
        assert len(evidence.alternatives) == 1 and evidence.evidence["eligible"] == 10
        binding = reads.Binding(
            term_id=term,
            version=evidence.version,
            question="Estimate open quantity",
            aliases=["Open quantity"],
        )
        proposal = reads.preview(winner.id, binding)
        assert proposal.contract["grain"] == ["id"]
        assert proposal.contract["allowed_joins"][0]["right"] == "receipts"
        decision = reads.ReviewRequest(
            version=evidence.version,
            action="approve",
            rationale="review-canary",
            binding=binding,
            definition_hash=proposal.definition_hash,
        )
        for forged in (
            {"version": "0" * 64},
            {"definition_hash": "0" * 64},
            {"binding": binding.model_copy(update={"question": "Other"})},
        ):
            with pytest.raises(reads.Conflict):
                reads.review(
                    winner.id, decision.model_copy(update=forged), actor="reviewer"
                )
        assert not store().query_read(
            select(s.discovery_intent).where(
                s.discovery_intent.c.database_id == s.profiling_run.c.database_id,
                s.profiling_run.c.id == f.run,
            )
        )
        receipt = reads.review(winner.id, decision, actor="reviewer")
        assert receipt.definition_hash == proposal.definition_hash
        with pytest.raises(reads.Conflict):
            reads.review(winner.id, decision, actor="reviewer")
        assert (
            "review-canary"
            not in reads.evidence(winner.id, admin=False).model_dump_json()
        )
        staged = publication.stage_definition(
            receipt.definition_id,
            definition_hash=receipt.definition_hash,
            actor="publisher",
        )
        approved = reads.evidence(winner.id, admin=True)
        assert approved.reviews[0]["reviewer"] == "reviewer"
        assert approved.definitions[0]["publication_id"] == staged["id"]
        assert approved.publication_status == "staged"
        denied = evidence.alternatives[0].id
        old = reads.evidence(denied, admin=True)
        f.discover(check)
        with pytest.raises(reads.Conflict):
            reads.review(
                denied,
                reads.ReviewRequest(
                    version=old.version, action="reject", rationale="old"
                ),
                actor="reviewer",
            )
        pii = tags.get_or_create_tag(name=tags.PII_TAG_NAME)["id"]
        tags.attach_tag(tag_id=pii, kind=tags.TARGET_COLUMN, item_id=check.right.amount)
        assert not reads.hypotheses(admin=True, table_id=check.left.table)
        assert not reads.table(check.left.table, admin=True).findings
        with pytest.raises(LookupError):
            reads.evidence(winner.id, admin=True)
    finally:
        store().query_write(s.term.delete().where(s.term.c.id == term))


def test_small_complements_cannot_be_recovered_by_profile_selection(
    source: PostgresDatabase,
) -> None:
    f = Fixture(
        source, "CREATE TABLE large AS SELECT i AS k FROM generate_series(1,1001) i"
    )
    tid = f.tables["large"]
    old = f.profile
    f.discover()
    sample = profiling.submit_profile([tid], requester="operator")
    assert profiling.execute_profile(sample) == "succeeded"
    assert reads.table(tid, run_id=sample, admin=True).profile.row_count == 1000
    assert reads.table(tid, run_id=sample, admin=False).profile is None
    source.execute("INSERT INTO large VALUES (1002)")
    fresh = profiling.submit_profile([tid], mode="full", requester="operator")
    assert profiling.execute_profile(fresh) == "succeeded"
    assert reads.table(tid, admin=False).profile.run_id == fresh
    assert not reads.table(tid, run_id=old, admin=False).findings
    assert reads.table(tid, run_id=old, admin=True).findings
    history = reads.history(tid, admin=False)
    assert [entry.row_count for entry in history] == [1002, None, None]
    assert all(entry.changes is None for entry in history)


def test_boundary_ten_and_review_only_evidence(source: PostgresDatabase) -> None:
    from auto_ontology.ingestion_service.discovery.checks import Allocation

    f = Fixture(
        source,
        """
        CREATE TABLE categories AS SELECT
            CASE WHEN i<=10 THEN 'first-canary' ELSE 'second-canary' END AS even,
            CASE WHEN i<=9 THEN 'third-canary' ELSE 'fourth-canary' END AS rare
        FROM generate_series(1,20) i;
        CREATE TABLE amounts (id int,line int,price int,discount int);
        INSERT INTO amounts VALUES (1,1,12,NULL),(1,2,10,NULL);
        CREATE TABLE tender(id int,paid int);
        INSERT INTO tender VALUES (1,7);
    """,
    )
    tid = f.tables["categories"]
    visible = reads.table(tid, admin=False)
    even, rare = visible.columns
    assert even.statistics["category"]["ranked_counts"] == [10, 10]
    assert "category" not in rare.statistics
    assert "canary" not in visible.model_dump_json()
    f.discover(
        Allocation(
            left=f.side("amounts", "id", "price"),
            right=f.side("tender", "id", "paid"),
            discount=f.columns["amounts", "discount"],
            line_id=f.columns["amounts", "line"],
            constraint_ref="constraint-canary",
        )
    )
    alternatives = reads.hypotheses(admin=False, run_id=f.run)
    assert len(alternatives) == 2
    for option in alternatives:
        viewer = reads.evidence(option.id, admin=False)
        assert viewer.evidence == {"withheld": True}
        assert viewer.limitation == "line_allocation_not_identifiable"
        evidence = reads.evidence(option.id, admin=True)
        assert "line_discounts" not in evidence.model_dump_json()
        assert "constraint-canary" not in evidence.model_dump_json()
        assert evidence.evidence["two_solutions"] == 1
        decision = reads.ReviewRequest(
            version=evidence.version,
            action="request_evidence",
            rationale="review-canary",
        )
        receipt = reads.review(option.id, decision, actor="reviewer")
        assert not receipt.definition_id
        assert not reads.evidence(option.id, admin=False).reviews
