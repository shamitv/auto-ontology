# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Exercise reviewed semantic constraints with real discovery and PostgreSQL."""

from collections.abc import Iterator

import pytest
from sqlalchemy import select

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.dal.tags import (
    PII_TAG_NAME,
    TARGET_COLUMN,
    TARGET_TERM,
    TARGET_TABLE,
    attach_tag,
    get_or_create_tag,
)
from auto_ontology.dal.terms import upsert_table_term
from auto_ontology.ingestion_service.discovery.checks import Key, Relationship
from auto_ontology.semantic.constraints import service
from auto_ontology.semantic.constraints.models import (
    Conflict,
    ConstraintDraft,
    ConstraintView,
    ConstraintPublication,
    ConstraintReview,
)
from .test_discovery import Fixture


def _relationship(f: Fixture) -> Relationship:
    return Relationship(left=f.side("details", "a b"), right=f.side("lines", "a b"))


@pytest.fixture
def measured(source: PostgresDatabase) -> Iterator[tuple[Fixture, ConstraintDraft]]:
    f = Fixture(
        source,
        """
        CREATE TABLE lines(a int,b int,net numeric,issuer text,day date,currency text);
        CREATE TABLE details(a int,b int,shipment int);
        INSERT INTO lines VALUES
            (1,1,20,'issuer1','2025-01-01','USD'), (1,2,40,'issuer2','2025-01-02','EUR');
        INSERT INTO details VALUES (1,1,10);
        """,
        only=["lines", "details"],
    )
    term, _ = upsert_table_term(
        "Merchandise " + source.database_name, "Line amount", f.tables["lines"]
    )
    try:
        f.discover(_relationship(f))
        (item,) = service.inspect_constraints(
            f.tables["lines"], admin=True, zone_ids=None
        )[1]
        assert item.parent_keys == ["a", "b"] and item.child_keys == ["a", "b"]
        assert item.measures[0].terms[0].id == term
        yield (
            f,
            ConstraintDraft(
                comparison_id=item.comparison_id,
                term_id=term,
                measure_id=f.columns["lines", "net"],
                aggregations=["sum"],
                population="all_parents",
                join_policy="allow",
                issuer_column_id=f.columns["lines", "issuer"],
                issuer_value="issuer1",
                unit_column_id=f.columns["lines", "currency"],
                unit="USD",
            ),
        )
    finally:
        store().query_write(s.term.delete().where(s.term.c.id == term))


def _review(draft: ConstraintDraft, action: str = "approve") -> ConstraintView:
    version = service.preview(draft).version
    return service.review(
        ConstraintReview(
            draft=draft, version=version, action=action, rationale="internal review"
        ),
        actor="reviewer",
    )


def _publish(row: ConstraintView, *actions: str) -> ConstraintView:
    for action in actions:
        row = service.publish(
            ConstraintPublication(id=row.id, version=row.version, action=action),
            actor="publisher",
        )
    return row


def _active(draft: ConstraintDraft) -> ConstraintView:
    return _publish(_review(draft), "stage", "verify", "activate")


def test_activation_and_withdrawal(source: PostgresDatabase, measured) -> None:
    f, draft = measured
    name = source.database_name
    with pytest.raises(ValueError):
        service.preview(draft.model_copy(update={"unit_column_id": None}))
    with pytest.raises(Conflict):
        service.review(
            ConstraintReview(
                draft=draft, version="stale", action="approve", rationale="checked"
            ),
            actor="test",
        )
    reviewed = _review(draft)
    with pytest.raises(Conflict):
        _publish(reviewed, "activate")
    with pytest.raises(Conflict):
        _review(draft)
    version = _publish(reviewed, "stage", "verify")
    assert service.resolve(name, zone_ids=None) == []
    active = _publish(version, "activate")
    assert [event.action for event in active.history] == [
        "approve",
        "stage",
        "verify",
        "activate",
    ]
    assert service.resolve(name, zone_ids=None) == [active.rule]
    assert service.inspect_constraints(f.tables["lines"], zone_ids=[], admin=False) == (
        [],
        [],
    )
    (restricted,) = service.resolve(name, zone_ids=[])
    assert (
        restricted.blocked
        and not restricted.child_table
        and not restricted.issuer_value
    )
    assert "internal review" not in restricted.model_dump_json()
    assert service.resolve(name, zone_ids=None) == [active.rule]
    views, candidates = service.inspect_constraints(
        f.tables["details"], zone_ids=None, admin=False
    )
    assert not candidates and views[0].rule.issuer_value is None
    assert "internal review" not in views[0].model_dump_json()
    assert "reviewer" not in views[0].model_dump_json()
    alternative = _publish(
        _review(draft.model_copy(update={"join_policy": "preaggregate"})),
        "stage",
        "verify",
    )
    with pytest.raises(Conflict):
        _publish(alternative, "activate")
    _publish(active, "withdraw")
    assert service.resolve(name, zone_ids=None)[0].blocked
    replaced = _publish(alternative, "activate")
    assert service.resolve(name, zone_ids=None) == [replaced.rule]
    history = service.inspect_constraints(f.tables["lines"], zone_ids=None, admin=True)[
        0
    ]
    assert {v.status for v in history} == {"active", "superseded"}


@pytest.mark.parametrize(
    "drift", ["key", "relationship", "schema", "term", "full_profile"]
)
def test_drift_suspends_only_published_scope(
    source: PostgresDatabase, measured, drift: str
) -> None:
    f, draft = measured
    _active(draft)
    if drift == "key":
        source.execute("INSERT INTO lines SELECT * FROM lines WHERE b=2")
        f.discover(Key(table=f.tables["lines"], columns=f.cols("lines", "b a")))
    elif drift == "relationship":
        source.execute("INSERT INTO details VALUES (1,1,20)")
        f.discover(_relationship(f))
    elif drift == "full_profile":
        source.execute("INSERT INTO lines SELECT * FROM lines WHERE b=2")
        Fixture(source, only=["lines", "details"])
    elif drift == "term":
        store().query_write(
            s.term.update()
            .where(s.term.c.id == draft.term_id)
            .values(description="changed")
        )
    else:
        store().query_write(
            s.catalog_column.update()
            .where(s.catalog_column.c.id == draft.measure_id)
            .values(name="renamed_amount")
        )
    protected = service.resolve(source.database_name, zone_ids=None)
    assert protected and all(rule.blocked for rule in protected)
    if drift == "schema":
        assert {r.measure for r in protected} == {"net", "renamed_amount"}
    versions, _ = service.inspect_constraints(
        f.tables["lines"], admin=True, zone_ids=None
    )
    assert versions[0].status == "suspended" and versions[0].reason
    assert versions[0].history[-1].action == "suspend"
    if drift == "relationship":
        recent = service.inspect_constraints(
            f.tables["lines"], admin=True, zone_ids=None
        )[1]
        assert len(recent) == 1 and recent[0].cardinality == "one_to_many"
        next_draft = draft.model_copy(update={"comparison_id": recent[0].comparison_id})
        with pytest.raises(ValueError):
            service.preview(next_draft)
        next_draft.join_policy = "preaggregate"
        active = _active(next_draft)
        assert service.resolve(source.database_name, zone_ids=None) == [active.rule]


@pytest.mark.parametrize("kind", [TARGET_COLUMN, TARGET_TERM, TARGET_TABLE])
def test_privacy_purge_and_recovery(
    source: PostgresDatabase, measured, kind: str
) -> None:
    from auto_ontology.dal.tags import detach_tag

    f, draft = measured
    prior = _active(draft)
    tag_id = get_or_create_tag(name=PII_TAG_NAME)["id"]
    target = {
        TARGET_COLUMN: f.columns["details", "a"],
        TARGET_TERM: draft.term_id,
        TARGET_TABLE: f.tables["details"],
    }[kind]
    attach_tag(tag_id=tag_id, kind=kind, item_id=target)
    assert not store().query_read(
        select(s.semantic_constraint).where(s.semantic_constraint.c.id == prior.id)
    )
    (purged,) = service.resolve(source.database_name, zone_ids=None)
    assert purged.blocked and purged.measure == "net" and purged.term_name is None
    assert "issuer1" not in purged.model_dump_json()
    assert not service.inspect_constraints(
        f.tables["lines"], admin=True, zone_ids=None
    )[0]
    detach_tag(tag_id=tag_id, kind=kind, item_id=target)
    assert service.resolve(source.database_name, zone_ids=None)[0].blocked
    fresh = Fixture(source, only=["lines", "details"])
    fresh.discover(_relationship(fresh))
    latest = service.inspect_constraints(f.tables["lines"], admin=True, zone_ids=None)[
        1
    ][0]
    reviewed = _active(draft.model_copy(update={"comparison_id": latest.comparison_id}))
    assert service.resolve(source.database_name, zone_ids=None) == [reviewed.rule]


def test_confirmation_probe_rejects_unmatched_duplicate(
    source: PostgresDatabase, measured
) -> None:
    f, draft = measured
    staged = _publish(_review(draft), "stage")
    source.execute("INSERT INTO lines SELECT * FROM lines WHERE b=2")
    with pytest.raises(Conflict):
        _publish(staged, "verify")
    assert service.resolve(source.database_name, zone_ids=None) == []
    assert (
        service.inspect_constraints(f.tables["lines"], admin=True, zone_ids=None)[0][
            0
        ].status
        == "suspended"
    )


def test_disjoint_periods_and_issuers(source: PostgresDatabase, measured) -> None:
    from datetime import date

    f, draft = measured
    start = date(2025, 1, 2)
    period = {"date_column_id": f.columns["lines", "day"]}
    before = _active(draft.model_copy(update={**period, "valid_until": start}))
    after = _active(draft.model_copy(update={**period, "valid_from": start}))
    other = _active(draft.model_copy(update={"issuer_value": "issuer2", "unit": "EUR"}))
    _publish(before, "withdraw")
    rules = service.resolve(source.database_name, zone_ids=None)
    assert {rule.id for rule in rules if not rule.blocked} == {after.id, other.id}
    assert {rule.id for rule in rules if rule.blocked} == {before.id}


def test_same_database_name_wrong_connection_is_private(
    source: PostgresDatabase, measured, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, draft = measured
    active = _active(draft)
    with monkeypatch.context() as patch:
        patch.setattr(source, "matches_connection", lambda dsn: False)
        (denied,) = service.resolve(
            source.database_name, zone_ids=None, connector=source
        )
        assert denied.blocked and denied.term_id is None
        assert not denied.child_table and not denied.issuer_value
    assert service.resolve(source.database_name, zone_ids=None, connector=source) == [
        active.rule
    ]
    monkeypatch.setenv(
        "CONNECTION_STRINGS", "postgresql://changed@other/" + source.database_name
    )
    assert service.resolve(source.database_name, zone_ids=None)[0].blocked
    with pytest.raises(Conflict):
        _publish(active, "activate")


def test_activation_cannot_race_conflicting_rule(
    source: PostgresDatabase, measured
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    _, draft = measured
    staged = [
        _publish(
            _review(draft.model_copy(update={"join_policy": policy})), "stage", "verify"
        )
        for policy in ("allow", "preaggregate")
    ]

    def activate(row: ConstraintView) -> bool:
        try:
            return _publish(row, "activate").status == "active"
        except Conflict:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(activate, staged)) == [False, True]
    assert len(service.resolve(source.database_name, zone_ids=None)) == 1


def test_reject_request_and_unrelated_term(source: PostgresDatabase, measured) -> None:
    _, draft = measured
    for action in ("reject", "request_evidence"):
        row = _review(draft.model_copy(update={"issuer_value": action}), action)
        with pytest.raises(Conflict):
            _publish(row, "stage")
    f = Fixture(source, only=["child"])
    store().query_write(
        s.table__term.insert().values(term_id=draft.term_id, table_id=f.tables["child"])
    )
    with pytest.raises(ValueError):
        service.preview(draft)
    assert not service.resolve(source.database_name, zone_ids=None)


def test_effective_event_bindings_and_interval_drift(source: PostgresDatabase) -> None:
    from auto_ontology.ingestion_service.discovery.checks import Effective

    f = Fixture(
        source,
        """
        CREATE TABLE prices (sku int, price numeric, starts date, ends date);
        CREATE TABLE orders (sku int, placed date);
        INSERT INTO prices VALUES (1,10,'2025-01-01','2025-02-01'),(1,20,'2025-02-01',NULL);
        INSERT INTO orders VALUES (1,'2025-01-31'), (1,'2025-02-01');
        """,
        only=["prices", "orders"],
    )
    term, _ = upsert_table_term(
        "Prices " + source.database_name, "Net price", f.tables["prices"]
    )
    try:
        check = Effective(
            left=f.side("orders", "sku"),
            right=f.side("prices", "sku"),
            event_time=f.columns["orders", "placed"],
            start=f.columns["prices", "starts"],
            end=f.columns["prices", "ends"],
        )
        f.discover(check)
        (candidate,) = service.inspect_constraints(
            f.tables["prices"], admin=True, zone_ids=None
        )[1]
        active = _active(
            ConstraintDraft(
                comparison_id=candidate.comparison_id,
                term_id=term,
                measure_id=f.columns["prices", "price"],
                unit="USD",
                aggregations=["avg"],
                join_policy="preaggregate",
                population="all_parents",
            )
        )
        assert active.rule.start_column == "starts" and active.rule.end_column == "ends"
        assert active.rule.event_column == "placed"
        source.execute("UPDATE prices SET ends='2025-03-01' WHERE ends IS NOT NULL")
        f.discover(check)
        assert service.resolve(source.database_name, zone_ids=None)[0].blocked
    finally:
        store().query_write(s.term.delete().where(s.term.c.id == term))


def test_invalid_receipt_keeps_measure_reserved(
    source: PostgresDatabase, measured
) -> None:
    _, draft = measured
    active = _active(draft)
    v = s.semantic_constraint
    store().query_write(v.update().where(v.c.id == active.id).values(history=[]))
    (protected,) = service.resolve(source.database_name, zone_ids=None)
    assert protected.blocked and protected.measure == "net"
    (row,) = store().query_read(
        select(v.c.status, v.c.reason).where(v.c.id == active.id)
    )
    assert row == dict(status="suspended", reason="receipt_changed")
