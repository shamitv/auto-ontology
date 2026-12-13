# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The hypothesis, its reviewed definition and its publication are different records."""

from collections.abc import Iterator
from datetime import date
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import select

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s, tags
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service.discovery import (
    propose_definition,
    read_definition,
    read_hypotheses,
    review_hypothesis,
)
from auto_ontology.ingestion_service.discovery.checks import (
    Allocation,
    Experiment,
    Reconcile,
)
from .test_discovery import Fixture, shipment_fixture


@pytest.fixture
def term_id() -> Iterator[str]:
    t = s.term
    ident = store().query_write(
        t.insert()
        .values(
            name=f"Test term {uuid4()}",
            description="Human edited",
            description_certified=True,
        )
        .returning(t.c.id)
    )[0]["id"]
    try:
        yield ident
    finally:
        store().query_write(t.delete().where(t.c.id == ident))


def _link(term_id: str, table_id: str) -> None:
    store().query_write(
        s.table__term.insert().values(term_id=term_id, table_id=table_id)
    )


def _discover(f: Fixture, check: Experiment) -> str:
    f.discover(check)
    return next(v["id"] for v in read_hypotheses(f.run) if v["verdict"] == "supported")


def _approve(hypothesis_id: str, definition_id: str | None = None) -> str:
    return review_hypothesis(
        hypothesis_id,
        definition_id=definition_id,
        action="approve",
        reviewer="reviewer",
        rationale="Verified controls at the line grain",
    )


def test_approval_is_bound_to_exact_scope(
    source: PostgresDatabase, term_id: str
) -> None:
    _, original = shipment_fixture(source)
    f = Fixture(
        source,
        """
        ALTER TABLE updates ADD COLUMN happened_at timestamptz
            DEFAULT '2026-03-01 01:00:00+05:30';
    """,
    )
    check = original.model_copy(
        update=dict(
            cohort="target_month",
            event_date=f.columns["updates", "happened_at"],
            valid_from=date(2026, 2, 2),
            valid_until=date(2026, 4, 1),
        )
    )
    version = _discover(f, check)
    question = "Estimate the open shipment"
    with pytest.raises(ValueError, match="participating"):
        propose_definition(version, term_id=term_id, question=question)
    _link(term_id, check.left.table)
    for suffix in ("for issuer wrong", "issuer wrong", "in 2025-02", "2025-02 UTC"):
        with pytest.raises(ValueError, match="unqualified"):
            propose_definition(
                version, term_id=term_id, question=f"{question} {suffix}"
            )
        with pytest.raises(ValueError, match="unqualified"):
            propose_definition(
                version, term_id=term_id, question=question, aliases=[f"Other {suffix}"]
            )
    alias = "Expected shipment"
    ident = propose_definition(
        version, term_id=term_id, question=question, aliases=[alias]
    )
    assert ident == propose_definition(
        version, term_id=term_id, question=question, aliases=[alias]
    )
    other = propose_definition(version, term_id=term_id, question=question)
    assert other != ident
    with pytest.raises(ValueError, match="approval"):
        read_definition(ident, approved=True)
    approval = _approve(version, ident)
    reviewed = read_definition(ident, approved=True)
    assert reviewed["term"]["description"] == "Human edited"
    assert reviewed["term"]["description_certified"]
    assert reviewed["review_id"] == approval
    contract = reviewed["contract"]
    assert contract["issuer_hash"] == sha256(b"main").hexdigest()
    assert contract["period_start"] == "2026-02-01"
    assert (contract["valid_from"], contract["valid_until"]) == (
        "2026-02-02",
        "2026-03-01",
    )
    assert contract["operations"] == ["sum", "latest"]
    assert contract["aliases"] == [alias]
    assert contract["grain"] == check.left.keys and contract["unit"] == "each"
    assert {j["right"] for j in contract["allowed_joins"]} == {
        check.right.table,
        check.population.table,
    }
    assert contract["alternatives"][0]["verdict"] == "contradicted"
    assert not store().query_read(
        select(s.discovery_publication).where(
            s.discovery_publication.c.definition_id == ident
        )
    )
    with pytest.raises(ValueError, match="approval"):
        read_definition(other, approved=True)
    store().query_write(
        s.term.update().where(s.term.c.id == term_id).values(description="Different")
    )
    with pytest.raises(ValueError, match="identity"):
        read_definition(ident, approved=True)


def test_historical_approval_cannot_authorize_a_new_definition(
    source: PostgresDatabase,
    term_id: str,
) -> None:
    f, check = shipment_fixture(source)
    _link(term_id, check.left.table)
    version = _discover(f, check)
    _approve(version)
    ident = propose_definition(version, term_id=term_id, question="Estimated updates")
    with pytest.raises(ValueError, match="approval"):
        read_definition(ident, approved=True)

    newer = _discover(f, check)
    h = s.discovery_hypothesis
    store().query_write(
        h.update()
        .where(h.c.id == newer)
        .values(evidence=h.c.evidence.delete_path(["issuer_hash"]))
    )
    incomplete = propose_definition(newer, term_id=term_id, question="Estimated units")
    with pytest.raises(ValueError, match="scope-bound"):
        _approve(newer, incomplete)


def test_new_evidence_and_privacy_removal(
    source: PostgresDatabase, term_id: str
) -> None:
    f, check = shipment_fixture(source)
    _link(term_id, check.left.table)
    question = "Estimate open quantity"
    old = _discover(f, check)
    ident = propose_definition(old, term_id=term_id, question=question)
    review = _approve(old, ident)
    assert read_definition(ident)["current_evidence"]
    new = _discover(f, check)
    assert not read_definition(ident)["current_evidence"]
    with pytest.raises(ValueError, match="Newer"):
        read_definition(ident, approved=True)
    replacement = propose_definition(new, term_id=term_id, question=question)
    with pytest.raises(ValueError, match="match"):
        _approve(new, ident)
    _approve(new, replacement)
    review_hypothesis(
        old, action="supersede", successor_id=new, reviewer="r", rationale="Retested"
    )
    with pytest.raises(ValueError, match="approval"):
        read_definition(ident, approved=True)
    assert read_definition(replacement, approved=True)["review_id"]
    assert read_definition(ident)["review_id"] is None
    pii = tags.get_or_create_tag(name=tags.PII_TAG_NAME)["id"]
    tags.attach_tag(tag_id=pii, kind=tags.TARGET_COLUMN, item_id=check.status)
    for key in [ident, replacement]:
        with pytest.raises(LookupError):
            read_definition(key)
    assert not store().query_read(
        select(s.discovery_review).where(s.discovery_review.c.id == review)
    )


def test_ambiguous_definitions_are_review_only(
    source: PostgresDatabase, term_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.retrieval.text_to_sql.main import get_agent_response

    f = Fixture(
        source,
        """
        CREATE TABLE lines(id int,line int,price int,discount int,sold date);
        INSERT INTO lines VALUES (1,1,12,NULL,'2024-12-30'), (1,2,10,NULL,'2024-12-30');
        CREATE TABLE payments(id int,amount int,paid date);
        INSERT INTO payments VALUES (1,7,'2025-01-02');
    """,
    )
    left = f.side("lines", "id", "price")
    right = f.side("payments", "id", "amount")
    _link(term_id, left.table)
    f.discover(
        Allocation(
            left=left,
            right=right,
            discount=f.columns["lines", "discount"],
            line_id=f.columns["lines", "line"],
            constraint_ref="price bound",
        ),
        Reconcile(
            left=left,
            right=right,
            left_date=f.columns["lines", "sold"],
            right_date=f.columns["payments", "paid"],
        ),
    )
    limitations = set()
    for row in read_hypotheses(f.run):
        question = (
            "What is the line discount?"
            if row["request"]["kind"] == "allocation"
            else "How much should we report?"
        )
        ident = propose_definition(row["id"], term_id=term_id, question=question)
        contract = read_definition(ident)["contract"]
        limitations.add(contract["limitation"])
        assert contract["aggregation_limit"] == "review_only"
        assert "line_discounts" not in contract["formula"]
        with pytest.raises(ValueError, match="supported"):
            _approve(row["id"], ident)
    assert limitations == {
        "line_allocation_not_identifiable",
        "reporting_basis_required",
    }
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    for question, reason in [
        ("What is the line discount?", "basket total"),
        ("How much should we report?", "reporting basis"),
    ]:
        answer = get_agent_response(dict(question=question, connectors=[source]))
        assert reason in answer["response"]
        assert not answer.get("sql_code") and not answer.get("sql_response_from_db")
