# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Publication boundaries, checked with real PostgreSQL and the chat pipeline."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.dal.terms import upsert_table_term
from auto_ontology.ingestion_service.discovery import (
    propose_definition,
    read_definition,
    review_hypothesis,
    read_hypotheses,
    publication,
)
from auto_ontology.retrieval.text_to_sql.main import get_agent_response
from auto_ontology.server.custom_analyses import governed
from .test_discovery import shipment_fixture, Fixture

QUESTION = "What is the estimated quantity for open shipments"
BASE = "/api/governed_definitions/publications"
ADMIN = {"x-auto-ontology-user-id": "publisher"}


@pytest.fixture(autouse=True)
def _remove_test_terms(source: PostgresDatabase) -> Iterator[None]:
    """The source fixture removes catalog entries, terms have their own lifetime."""
    yield
    link, table, schema, db = (
        s.table__term,
        s.catalog_table,
        s.catalog_schema,
        s.catalog_database,
    )
    ids = (
        select(link.c.term_id)
        .select_from(link.join(table).join(schema).join(db))
        .where(db.c.name == source.database_name)
    )
    store().query_write(s.term.delete().where(s.term.c.id.in_(ids)))


def reviewed(f: Fixture, table: str) -> dict[str, Any]:
    (winner,) = [h for h in read_hypotheses(f.run) if h["verdict"] == "supported"]
    term = upsert_table_term("Open shipments", "Shipment updates", f.tables[table])
    assert term
    ident = propose_definition(
        winner["id"],
        term_id=term[0],
        question=QUESTION,
        aliases=["Open shipment quantity"],
    )
    review_hypothesis(
        winner["id"],
        reviewer="reviewer",
        action="approve",
        rationale="Compared receipts",
        definition_id=ident,
    )
    return read_definition(ident, approved=True)


def _stage(definition: dict[str, Any]) -> str:
    return publication.stage_definition(
        definition["id"], definition_hash=definition["definition_hash"], actor="manager"
    )["id"]


def ask(source: PostgresDatabase, question: str = QUESTION) -> dict[str, Any]:
    return get_agent_response(
        dict(question=question, connectors=[source], target_db=source.database_name)
    )


def _refusal(source: PostgresDatabase, question: str = QUESTION) -> None:
    answer = ask(source, question)
    assert not answer.get("sql_code") and not answer.get("sql_response_from_db")
    assert "estimated quantity is" not in answer["response"]


def test_publication_cycle(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    f, check = shipment_fixture(source)
    f.discover(check)
    definition = reviewed(f, "updates")
    _refusal(source)
    ident = _stage(definition)
    with pytest.raises(ValueError):
        publication.activate_publication(ident, actor="manager")
    receipt = publication.verify_publication(ident, actor="manager")
    assert receipt["status"] == "staged" and receipt["receipt"]["negative_refused"]
    _refusal(source)
    publication.activate_publication(ident, actor="manager")
    answer = ask(source, "Open shipment quantity for issuer main")
    assert "sum(v)" in answer["sql_code"]
    assert json.loads(answer["sql_response_from_db"][0]) == [
        {"k0": 12, "quantity": "8"}
    ]
    assert "8 each" in answer["response"]
    source.execute("UPDATE updates SET quantity=7 WHERE id=12 AND seq=2")
    assert "10 each" in ask(source)["response"]
    _refusal(source, QUESTION + " for issuer other")
    _refusal(source, QUESTION + " in 2025-01 UTC")
    publication.withdraw_publication(ident, actor="manager")
    _refusal(source)
    restored = _stage(definition)
    publication.verify_publication(restored, actor="manager")
    publication.activate_publication(restored, actor="manager")
    assert "10 each" in ask(source)["response"]
    source.execute("UPDATE receipts SET qty=4 WHERE id=2")
    _refusal(source)
    source.execute("UPDATE receipts SET qty=8 WHERE id=2")
    assert "10 each" in ask(source)["response"]
    source.execute("INSERT INTO updates SELECT * FROM updates WHERE id=12 AND seq=2")
    _refusal(source)
    source.execute("DELETE FROM updates WHERE id=12 AND seq=2")
    f.discover(check)
    _refusal(source)


def test_publication_quarantine(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    f, check = shipment_fixture(source)
    f.discover(check)
    definition = reviewed(f, "updates")
    pub = s.discovery_publication
    for boundary in ("verify", "activate", "execute"):
        ident = _stage(definition)
        if boundary != "verify":
            publication.verify_publication(ident, actor="manager")
        if boundary == "execute":
            publication.activate_publication(ident, actor="manager")
        store().query_write(
            pub.update().where(pub.c.id == ident).values(sql="SELECT 42")
        )
        with pytest.raises(ValueError):
            if boundary == "verify":
                publication.verify_publication(ident, actor="manager")
            elif boundary == "activate":
                publication.activate_publication(ident, actor="manager")
            else:
                publication.execute_rule(
                    ident, connector=source, issuer=None, month=None
                )
        assert publication.read_publication(ident)["status"] == "failed"
        _refusal(source)
    ident = _stage(definition)
    source.execute("UPDATE receipts SET qty=4 WHERE id=2")
    with pytest.raises(ValueError):
        publication.verify_publication(ident, actor="manager")
    assert (
        publication.read_publication(ident)["failure_category"] == "verification_failed"
    )


def test_purge_blocks_freeform_fallback(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.dal import tags
    from auto_ontology.retrieval.text_to_sql.react import agent

    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    f, check = shipment_fixture(source)
    f.discover(check)
    definition = reviewed(f, "updates")
    ident = _stage(definition)
    publication.verify_publication(ident, actor="manager")
    publication.activate_publication(ident, actor="manager")
    with monkeypatch.context() as m:
        m.setattr(
            publication,
            "read_definition",
            lambda *a, **kw: pytest.fail("Unrelated evidence"),
        )
        assert not publication.read_rule_candidates(
            source.database_name, questions=("List accounts",)
        )
    pii = tags.get_or_create_tag(name=tags.PII_TAG_NAME)["id"]
    tags.attach_tag(tag_id=pii, kind=tags.TARGET_COLUMN, item_id=check.right.amount)
    with pytest.raises(LookupError):
        publication.read_publication(ident)
    with pytest.raises(LookupError):
        read_definition(definition["id"])
    monkeypatch.setattr(
        agent, "run_episode", lambda *a, **kw: pytest.fail("Fallback SQL")
    )
    _refusal(source)
    _refusal(source, "OPEN   shipment quantity? for issuer main")


def test_overlapping_active_aliases_are_rejected(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    f, check = shipment_fixture(source)
    f.discover(check)
    first = _stage(reviewed(f, "updates"))
    publication.verify_publication(first, actor="manager")
    publication.activate_publication(first, actor="manager")
    # Different evidence identity, same questions, source, issuer and period.
    f.discover(check.model_copy(update={"independence_ref": "Other binding"}))
    second = _stage(reviewed(f, "updates"))
    publication.verify_publication(second, actor="manager")
    with pytest.raises(ValueError, match="Conflicting"):
        publication.activate_publication(second, actor="manager")
    assert "8 each" in ask(source)["response"]
    publication.withdraw_publication(first, actor="manager")
    publication.activate_publication(second, actor="manager")
    assert "8 each" in ask(source)["response"]


def test_gateway_lifecycle(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, check = shipment_fixture(source, received=5)
    f.discover(check)
    definition = reviewed(f, "updates")
    monkeypatch.setattr(governed, "is_admin", lambda actor: actor == "publisher")
    app = FastAPI()
    app.include_router(governed.router, prefix="/api")
    client = TestClient(app)
    payload = dict(
        definition_id=definition["id"], definition_hash=definition["definition_hash"]
    )
    assert client.post(BASE, json=payload).status_code == 401
    assert (
        client.post(
            BASE, json=payload, headers={"x-auto-ontology-user-id": "viewer"}
        ).status_code
        == 403
    )
    client.headers.update(ADMIN)
    assert client.post(BASE, json={**payload, "sql": "SELECT 1"}).status_code == 422
    assert (
        client.post(BASE, json={**payload, "definition_hash": "0" * 64}).status_code
        == 409
    )
    response = client.post(BASE, json=payload)
    assert response.status_code == 201
    url = f"{BASE}/{response.json()['id']}"
    assert client.post(url, json={"action": "activate"}).status_code == 409
    assert client.post(url, json={"action": "verify"}).status_code == 200
    assert client.post(url, json={"action": "activate"}).status_code == 200
    assert client.get(url).json()["status"] == "verified"
    assert "sql" not in client.get(url).json()
    assert client.delete(url).json()["status"] == "revoked"


def test_profiling_statements_are_private(source: PostgresDatabase) -> None:
    from psycopg import sql
    from contextlib import closing
    import os

    with closing(PostgresDatabase(os.environ["CONNECTION_STRINGS"])) as other:
        # Prove the caller can normally see an independent source session.
        source.execute("SELECT 1 AS ordinary_query")
        assert "ordinary_query" in str(other.get_queries()["query_text"].tolist())
        with source.profiling_snapshot() as snap:
            snap._one(sql.SQL("SELECT 1 AS private_query"))
            assert "private_query" not in str(
                other.get_queries()["query_text"].tolist()
            )


@pytest.mark.parametrize(("op", "expected"), [("first", "3"), ("maximum", "5")])
def test_ordered_readings_and_time_scope(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, op: str, expected: str
) -> None:
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    _, original = shipment_fixture(source, received=int(expected))
    f = Fixture(
        source,
        "ALTER TABLE updates ADD COLUMN at timestamptz DEFAULT '2026-03-01 01:00:00+05:30'",
    )
    check = original.model_copy(
        update=dict(
            cohort="target_month",
            event_date=f.columns["updates", "at"],
            alternatives=["sum", op],
        )
    )
    f.discover(check)
    definition = reviewed(f, "updates")
    ident = _stage(definition)
    publication.verify_publication(ident, actor="manager")
    publication.activate_publication(ident, actor="manager")
    answer = ask(source, QUESTION + " in 2026-02 UTC")
    assert expected + " each" in answer["response"]
    assert "2026-02-01" in answer["sql_code"] and "2026-03-01" in answer["sql_code"]
    _refusal(source, QUESTION + " in 2026-03 UTC")
    source.execute("UPDATE updates SET issuer='changed' WHERE id=12")
    _refusal(source)
