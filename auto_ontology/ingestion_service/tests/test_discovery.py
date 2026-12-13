# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Exercise production worker boundaries on isolated PostgreSQL fixtures."""

from __future__ import annotations

from typing import Any
import os
import psycopg
import pytest
from sqlalchemy import select

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.catalog.store.schemas import _column_ids_by_name, _table_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase, ProfileSnapshot
from auto_ontology.dal import schema as s, profiling as jobs
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling
from auto_ontology.ingestion_service.discovery import (
    execute_discovery,
    read_findings,
    submit_discovery,
    cancel_discovery,
)
from auto_ontology.ingestion_service.discovery.checks import (
    Key,
    Side,
    Relationship,
    Overlap,
    Quality,
    Check,
)


class Fixture:
    def __init__(
        self,
        source: PostgresDatabase,
        ddl: str = "",
        schema: str = "public",
        only: list[str] | None = None,
    ) -> None:
        if ddl:
            with psycopg.connect(os.environ["CONNECTION_STRINGS"]) as db:
                db.execute(ddl)
            ingest_catalog(source)
        self.tables = {
            n: i
            for (ns, n), i in _table_ids_by_name(source.database_name).items()
            if ns == schema and n != "excluded" and (not only or n in only)
        }
        self.columns = {
            (t, c): v
            for (ns, t, c), v in _column_ids_by_name(source.database_name).items()
            if ns == schema
        }
        self.profile = profiling.submit_profile(
            list(self.tables.values()), requester="test", mode="full"
        )
        assert profiling.execute_profile(self.profile) == "succeeded"

    def side(
        self,
        table: str,
        keys: str,
        amount: str | None = None,
        unit: str = "USD",
        **extra: Any,
    ) -> Side:
        return Side(
            table=self.tables[table],
            keys=self.cols(table, keys),
            amount=self.columns[table, amount] if amount else None,
            unit=unit if amount else None,
            **extra,
        )

    def cols(self, table: str, names: str) -> list[str]:
        return [self.columns[table, c] for c in names.split()]

    def discover(
        self, *checks: Check, expected: str = "succeeded", **kwargs: Any
    ) -> list[dict[str, Any]]:
        self.run = submit_discovery(
            self.profile, requester="test", checks=list(checks) or None, **kwargs
        )
        status = execute_discovery(self.run)
        items = read_findings(self.run)
        assert status == expected, [
            (r.get("request", {}).get("kind"), r.get("failure_category")) for r in items
        ]
        return [r["observations"] for r in items]


def test_declarations_and_budget(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = Fixture(source)
    fixture.discover()
    items = read_findings(fixture.run)
    assert sum(r["request"]["kind"] == "relationship" for r in items) == 2
    assert {
        r["observations"]["declarations"][0]
        for r in items
        if r["request"]["kind"] == "relationship"
    } == {"first_key", "second_key"}
    assert all(
        r["observations"]["left"]["coverage"] == 1
        for r in items
        if r["request"]["kind"] == "relationship"
    )
    key = Key(table=fixture.tables["child"], columns=fixture.cols("child", "x"))
    fixture.discover(*[key] * 34, expected="partial")
    items = read_findings(fixture.run)
    assert sum(r["statements"] for r in items) == 100
    assert items[-1]["failure_category"] == "statement_budget"
    monkeypatch.setenv("PREVENT_SEMANTIC_FK_DB_QUERIES", "1")
    fixture.discover(key, expected="failed")
    assert read_findings(fixture.run)[0]["failure_category"] == "probes_disabled"


def test_keys_and_coverage(source: PostgresDatabase) -> None:
    f = Fixture(
        source,
        """
      CREATE TABLE accounts(issuer int, local_id int, label text);
      INSERT INTO accounts SELECT i%2,i/2,CASE WHEN i%2=0 THEN 'A' ELSE 'B' END FROM generate_series(0,39)i;
      CREATE TABLE events(id int);
      INSERT INTO events VALUES(1),(1),(2),(3),(NULL);
      CREATE TABLE headers(id int, amount numeric);
      INSERT INTO headers VALUES(1,10.25),(2,20);
    """,
    )
    k = Key(
        table=f.tables["accounts"],
        columns=f.cols("accounts", "local_id"),
        qualifiers=f.cols("accounts", "issuer"),
        segments=f.cols("accounts", "issuer"),
        role="local_account",
    )
    events = f.side("events", "id")
    quality, keys, bad, join = f.discover(
        Quality(table=k.table),
        k,
        Key(table=events.table, columns=events.keys),
        Relationship(left=events, right=f.side("headers", "id", "amount")),
    )
    assert any(c["possible_category"] for c in quality["columns"])
    assert keys["minimal"] == [k.columns + k.qualifiers]
    assert keys["candidates"][0]["collisions"] == 20
    assert keys["candidates"][1]["failed_segments"] == 0
    assert not bad["minimal"]
    assert (
        join["left"]["coverage"] == 0.75
        and join["left"]["orphan"] == 1
        and join["left"]["all_null"] == 1
    )
    assert join["right"]["amounts"]["repeated"] == "10.25"
    assert join["right"]["amounts"]["preaggregated"] == "30.25"
    assert join["right"]["amounts"]["joined"] == "40.50"


def test_overlap_and_partial_keys(source: PostgresDatabase) -> None:
    f = Fixture(
        source,
        """
      CREATE TABLE copies(x int,y int,p numeric);
      INSERT INTO copies VALUES(1,1,10),(1,2,20);
      CREATE TABLE feed AS TABLE copies;
      INSERT INTO feed VALUES(1,1,10);
    """,
    )
    a = f.side("copies", "x y")
    b = f.side("feed", "x y")
    check = Overlap(
        left=a,
        right=b,
        left_payload=f.cols("copies", "p"),
        right_payload=f.cols("feed", "p"),
    )
    (clean,) = f.discover(check)
    assert clean["agreeing_keys"] == clean["distinct_events"] == 2
    source.execute("INSERT INTO feed VALUES (1,2,21)")
    (conflict,) = f.discover(check)
    assert conflict["distinct_events"] is None and conflict["conflicts"] == 1
    source.execute("UPDATE copies SET x=NULL")
    (empty,) = f.discover(Relationship(left=a, right=b))
    assert empty["left"]["partial"] == 2 and empty["left"]["coverage"] is None


def test_worker_safety(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = Fixture(source)
    key = Key(table=f.tables["parent"], columns=f.cols("parent", "a b"))
    with pytest.raises(ValueError):
        submit_discovery(
            f.profile,
            requester="test",
            checks=[Key(table=key.table, columns=["not_id"])],
        )
    sample = profiling.submit_profile([key.table], requester="sample")
    profiling.execute_profile(sample)
    with pytest.raises(ValueError):
        submit_discovery(sample, requester="test")
    rid = submit_discovery(f.profile, requester="test", checks=[key])
    with pytest.raises(ValueError):
        profiling.execute_profile(rid)
    assert cancel_discovery(rid) and jobs.run_status(rid) == "cancelled"
    assert read_findings(rid)[0]["status"] == "cancelled"
    f.discover(key)
    with monkeypatch.context() as m:
        m.setattr(profiling, "pii_tagged_column_ids", lambda _: set(key.columns))
        assert read_findings(f.run)[0]["status"] == "withheld"

    def fail(*args: Any, **kwargs: Any) -> None:
        raise TimeoutError

    monkeypatch.setattr(ProfileSnapshot, "_one", fail)
    assert f.discover(key, expected="failed") == [None]
    assert read_findings(f.run)[0]["failure_category"] == "timeout"
    assert not store().query_read(
        select(s.discovery_hypothesis)
        .join(s.discovery_comparison)
        .where(s.discovery_comparison.c.run_id == f.run)
    )


def test_history_and_independent_totals(source: PostgresDatabase) -> None:
    from auto_ontology.ingestion_service.discovery.checks import History, Reconcile

    f = Fixture(
        source,
        """
    CREATE TABLE lines(issuer text,d date,id int,amount numeric,discount numeric);
    INSERT INTO lines VALUES ('A','2020-01-01',1,100,5),('A','2020-01-02',2,100,0),
        ('A','2020-01-05',3,100,5),('B','2020-01-05',4,100,5);
    CREATE TABLE settlements AS SELECT issuer,d,id,CASE WHEN id=3 THEN 95 ELSE 100 END paid FROM lines;
    CREATE TABLE journal(id int,debit numeric,credit numeric);
    INSERT INTO journal VALUES (1,90,100),(2,100,90);
    """,
    )
    hist = History(
        left=f.side("lines", "issuer d id", "amount"),
        right=f.side("settlements", "issuer d id", "paid"),
        issuer=f.columns["lines", "issuer"],
        day=f.columns["lines", "d"],
        adjustment=f.columns["lines", "discount"],
    )
    journal = Reconcile(
        left=f.side("journal", "id", "debit"), right=f.side("journal", "id", "credit")
    )
    result, errors = f.discover(hist, journal)
    assert result["controls"] == 1
    assert [r["reading"] for r in result["spans"]] == [
        "original",
        "subtract",
        "original",
    ]
    assert result["spans"][1]["previous_support"] == "2020-01-01"
    assert result["spans"][1]["first_support"] == "2020-01-05"
    assert (
        errors["signed_error"] == "0"
        and errors["absolute_error"] == "20"
        and not errors["agrees"]
    )


def test_temporal_boundaries_and_replays(source: PostgresDatabase) -> None:
    from auto_ontology.ingestion_service.discovery.checks import (
        Effective,
        Calendar,
        Replay,
    )

    f = Fixture(
        source,
        """
        CREATE TABLE versions(id int,lo date,hi date,tier text);
        INSERT INTO versions VALUES (1,'2020-01-01','2020-01-02','a'),(1,'2020-01-02',NULL,'b'),
          (2,'2020-01-02','2020-01-05','a'),(2,'2020-01-04','2020-01-06','b');
        CREATE TABLE events(id int,d date,tier text,qty int);
        INSERT INTO events VALUES (1,'2020-01-02','b',0),(2,'2020-01-01',NULL,1),(2,'2020-01-04','b',1);
        CREATE TABLE feeds(id int,starts date,ends date);
        INSERT INTO feeds VALUES (1,'2020-01-02','2020-01-03'),(2,'2019-01-01','2019-03-01'),(3,NULL,NULL);
        CREATE TABLE messages(id int,issuer int,seq int);
        INSERT INTO messages VALUES (1,9,1),(2,9,2);
        CREATE TABLE intake(id int,arrival timestamp);
        INSERT INTO intake VALUES (1,'2020-01-03'),(1,'2020-01-04'),(2,'2020-01-01');
    """,
    )
    c = f.columns
    match, daily, messages = f.discover(
        Effective(
            left=f.side("events", "id"),
            right=f.side("versions", "id"),
            event_time=c["events", "d"],
            start=c["versions", "lo"],
            end=c["versions", "hi"],
            observed=c["events", "tier"],
            expected=c["versions", "tier"],
            time_basis="local_day",
        ),
        Calendar(
            left=f.side("feeds", "id"),
            right=f.side("events", "id", "qty", "pieces"),
            feed_start=c["feeds", "starts"],
            feed_end=c["feeds", "ends"],
            day=c["events", "d"],
            since="2020-01-01",
            through="2020-01-04",
            cadence_ref="daily v1",
        ),
        Replay(
            left=f.side("messages", "id"),
            right=f.side("intake", "id"),
            stream=f.cols("messages", "issuer"),
            sequence=c["messages", "seq"],
            arrived_at=c["intake", "arrival"],
        ),
    )
    assert (
        match["overlaps"]
        == match["multiple"]
        == match["single"]
        == match["uncovered"]
        == 1
    )
    assert not match["disagreements"]
    assert daily["expected"] == 2 and daily["missing"] == daily["measured_zero"] == 1
    assert (
        messages["logical"] == 2
        and messages["replays"] == messages["out_of_order"] == 1
    )


def test_process_reconciliation(source: PostgresDatabase) -> None:
    from auto_ontology.ingestion_service.discovery.checks import (
        Inventory,
        Promotion,
        Reconcile,
    )

    f = Fixture(
        source,
        """
        CREATE TABLE sales(id int,discount numeric);
        INSERT INTO sales VALUES (1,1),(2,0),(3,NULL),(4,42);
        CREATE TABLE promos(id int,code text);
        INSERT INTO promos VALUES (1,' '),(2,'NONE'),(4,'promo');
        CREATE TABLE inventory(id int,sku int,day date,qty int);
        INSERT INTO inventory VALUES (1,1,'2020-01-01',12),(1,1,'2020-01-03',9);
        CREATE TABLE movements(id int,lot int,at timestamptz,delta int);
        INSERT INTO movements VALUES (1,99,'2020-01-03 00:00Z',-3);
        CREATE TABLE lots(lot int,sku int);
        INSERT INTO lots VALUES (99,1);
        CREATE TABLE refund(id int,at date,amount int);
        INSERT INTO refund VALUES(1,'2020-02-01',20),(2,'2020-03-01',30);
        CREATE TABLE payment(id int,at date,amount int);
        INSERT INTO payment VALUES(1,'2020-03-01',20);
    """,
    )
    c = f.columns
    promos, stock, refund = f.discover(
        Promotion(
            left=f.side("sales", "id", "discount"),
            right=f.side("promos", "id"),
            code=c["promos", "code"],
            explicit_none="NONE",
        ),
        Inventory(
            left=f.side("inventory", "id sku", "qty", "each"),
            right=f.side("movements", "id lot", "delta", "each"),
            mapping=f.side("lots", "lot"),
            mapped_id=c["lots", "sku"],
            close_day=c["inventory", "day"],
            movement_time=c["movements", "at"],
            zone="UTC",
        ),
        Reconcile(
            left=f.side("refund", "id", "amount"),
            right=f.side("payment", "id", "amount"),
            left_date=c["refund", "at"],
            right_date=c["payment", "at"],
            time_basis="settlement",
        ),
    )
    assert promos["absent"]["observed"] == 0 and promos["blank"]["positive"] == 1
    assert promos["explicit_none"]["zero"] == promos["named"]["positive"] == 1
    assert stock["gaps"] == stock["eligible"] == 1 and stock["absolute_error"] == "0"
    assert refund["limitation"] == "reporting_basis_required"
    assert (
        refund["missing_right"] == refund["shifted_periods"] == 1
        and not refund["agrees"]
    )


def shipment_fixture(
    source: PostgresDatabase, received: int = 8
) -> tuple[Fixture, Any]:
    from auto_ontology.ingestion_service.discovery.checks import Experiment

    f = Fixture(
        source,
        f"""
        CREATE TABLE updates AS
        SELECT i AS id,CASE WHEN i=11 THEN 'other' ELSE 'main' END AS issuer,
             i*10+s AS msg,s AS seq,CASE WHEN s=1 THEN 3 ELSE 5 END AS quantity
        FROM generate_series(1,12) i, generate_series(1,2) s WHERE i<>1 OR s=1;
        CREATE TABLE completed AS SELECT i AS id,CASE WHEN i=12 THEN 'open' ELSE 'closed' END AS state FROM generate_series(1,12) i;
        CREATE TABLE receipts AS SELECT i AS id,CASE WHEN i=1 THEN 3 WHEN i=11 THEN 5 ELSE {received} END AS qty FROM generate_series(1,11) i;
    """,
    )
    return f, Experiment(
        left=f.side("updates", "id", "quantity", "each"),
        right=f.side("receipts", "id", "qty", "each"),
        population=f.side("completed", "id"),
        status=f.columns["completed", "state"],
        completed="closed",
        target_status="open",
        issuer=f.columns["updates", "issuer"],
        sequence=f.columns["updates", "seq"],
        message=f.cols("updates", "issuer msg"),
        independence_ref="receiving v1",
    )


@pytest.mark.parametrize(
    ("received", "expected", "prediction"),
    [(8, "sum", "8"), (5, "latest", "5"), (99, None, None)],
)
def test_independent_controls(
    source: PostgresDatabase,
    received: int,
    expected: str | None,
    prediction: str | None,
) -> None:
    f, check = shipment_fixture(source, received)
    (result,) = f.discover(check)
    assert (
        result.get("operation") == expected and result.get("prediction") == prediction
    ), result
    assert result["state"] == ("supported" if expected else "contradicted")
    source.execute("DELETE FROM receipts WHERE id=1")
    (incomplete,) = f.discover(check)
    assert (
        incomplete["state"] == "insufficient_evidence"
        and "prediction" not in incomplete
    )


def test_proposals_and_timeout(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.ingestion_service.discovery import experiments

    f, check = shipment_fixture(source)
    proposed = check.model_copy(update={"alternatives": []})
    monkeypatch.setattr(experiments, "get_llm_client", lambda: object())

    def propose(client: Any, messages: list[Any], schema: Any) -> Any:
        assert not profiling._active
        prompt = messages[1].content
        assert "histogram" not in prompt and "main" not in prompt
        return schema(
            operations=["sum", "latest"],
            predicted_column=check.left.amount,
            independent_column=check.right.amount,
            population_status=check.status,
            disproof="nonzero_completed_residual",
        )

    monkeypatch.setattr(experiments, "invoke_with_structured_output", propose)
    (result,) = f.discover(proposed, model_proposals=True)
    assert result["operation"] == "sum" and result["model"] == "accepted"
    monkeypatch.setattr(
        experiments,
        "invoke_with_structured_output",
        lambda *_: {"operations": ["DELETE", "latest"]},
    )
    (fallback,) = f.discover(check, model_proposals=True)
    assert fallback["operation"] == "sum" and fallback["model"] == "unavailable"
    original = ProfileSnapshot._one
    reads = 0

    def timeout(self: ProfileSnapshot, statement: Any, params: tuple = ()) -> Any:
        nonlocal reads
        if "WITH updates" in statement.as_string():
            reads += 1
            if reads == 2:
                raise TimeoutError
        return original(self, statement, params)

    monkeypatch.setattr(ProfileSnapshot, "_one", timeout)
    assert f.discover(check, expected="failed") == [None]
    assert not store().query_read(
        select(s.discovery_hypothesis)
        .join(s.discovery_comparison)
        .where(s.discovery_comparison.c.run_id == f.run)
    )


def test_missing_allocation_and_review_log(source: PostgresDatabase) -> None:
    from auto_ontology.ingestion_service.discovery import (
        read_hypotheses,
        review_hypothesis,
    )
    from auto_ontology.ingestion_service.discovery.checks import Allocation

    f = Fixture(
        source,
        """
        CREATE TABLE basket(id int,line int,amount int,discount int);
        INSERT INTO basket VALUES (1,1,12,NULL),(1,2,10,NULL);
        CREATE TABLE tenders(id int,paid int);
        INSERT INTO tenders VALUES (1,7);
    """,
    )
    (data,) = f.discover(
        Allocation(
            left=f.side("basket", "id", "amount"),
            right=f.side("tenders", "id", "paid"),
            discount=f.columns["basket", "discount"],
            line_id=f.columns["basket", "line"],
            constraint_ref="discount between zero and price",
        )
    )
    assert (
        data["net"] == "7"
        and data["unallocated"] == "15"
        and data["state"] == "ambiguous"
    )
    a, b = read_hypotheses(f.run)
    assert {tuple(r["formula"]["line_discounts"]) for r in (a, b)} == {
        ("5", "10"),
        ("12", "3"),
    }
    with pytest.raises(ValueError, match="supported"):
        review_hypothesis(a["id"], action="approve", reviewer="r", rationale="guess")
    for row, action in [(a, "reject"), (b, "request_evidence")]:
        review_hypothesis(
            row["id"], reviewer="r", action=action, rationale="unverified"
        )
    assert {r["reviews"][0]["action"] for r in read_hypotheses(f.run)} == {
        "request_evidence",
        "reject",
    }


def test_versioned_approval_and_privacy(source: PostgresDatabase) -> None:
    from auto_ontology.ingestion_service.discovery import (
        read_hypotheses,
        review_hypothesis,
    )
    from auto_ontology.dal.tags import (
        attach_tag,
        PII_TAG_NAME,
        get_or_create_tag,
        TARGET_COLUMN,
    )

    f, check = shipment_fixture(source)

    def supported() -> str:
        f.discover(check)
        return next(
            r["id"] for r in read_hypotheses(f.run) if r["verdict"] == "supported"
        )

    stale = supported()
    old = supported()
    first = f.run
    with pytest.raises(ValueError, match="Newer"):
        review_hypothesis(stale, action="approve", reviewer="r", rationale="old")
    review_hypothesis(old, action="approve", reviewer="r", rationale="controls agree")
    new = supported()
    review_hypothesis(new, action="approve", reviewer="r", rationale="rechecked")
    review_hypothesis(
        old, action="supersede", reviewer="r", rationale="refreshed", successor_id=new
    )
    record = next(r for r in read_hypotheses(first) if r["id"] == old)
    assert record["verdict"] == "supported" and [
        r["action"] for r in record["reviews"]
    ] == ["approve", "supersede"]
    pii = get_or_create_tag(name=PII_TAG_NAME)["id"]
    attach_tag(tag_id=pii, kind=TARGET_COLUMN, item_id=check.right.amount)
    assert not read_hypotheses(first) and not read_findings(f.run)
    assert not store().query_read(
        select(s.discovery_review).where(
            s.discovery_review.c.hypothesis_id.in_([old, new])
        )
    )


def test_restricted_or_stale_proposals(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import timedelta
    from auto_ontology.ingestion_service.discovery import experiments

    f, check = shipment_fixture(source)

    def forbidden() -> None:
        pytest.fail("No model input permitted")

    monkeypatch.setattr(experiments, "get_llm_client", forbidden)
    table = s.table_profile
    store().query_write(
        table.update()
        .where(table.c.run_id == f.profile)
        .values(snapshot_at=table.c.snapshot_at - timedelta(days=1))
    )
    (result,) = f.discover(check, model_proposals=True)
    assert result["model"] == "stale_profile" and result["state"] == "supported"
    source.execute("DELETE FROM receipts WHERE id>=10")
    f = Fixture(source)
    (result,) = f.discover(check, model_proposals=True)
    assert result["model"] == "restricted_population"
    with pytest.raises(ValueError):
        submit_discovery(
            f.profile,
            requester="test",
            checks=[check.model_copy(update={"alternatives": ["sum", "drop"]})],
        )
    with pytest.raises(ValueError):
        submit_discovery(
            f.profile,
            requester="test",
            checks=[check.model_copy(update={"issuer": check.right.amount})],
        )


def test_snapshot_and_publication_fences(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.ingestion_service.discovery import read_hypotheses

    f, check = shipment_fixture(source)
    original = ProfileSnapshot._one
    reads = 0

    def mutate(self: ProfileSnapshot, statement: Any, params: tuple = ()) -> Any:
        nonlocal reads
        value = original(self, statement, params)
        if "WITH updates" in statement.as_string():
            reads += 1
            if reads == 1:
                source.execute("UPDATE receipts SET qty=5 WHERE id BETWEEN 2 AND 10")
        return value

    monkeypatch.setattr(ProfileSnapshot, "_one", mutate)
    (before,) = f.discover(check)
    (after,) = f.discover(check)
    assert before["operation"] == "sum" and after["operation"] == "latest"

    def cancel(self: ProfileSnapshot, statement: Any, params: tuple = ()) -> Any:
        value = original(self, statement, params)
        if "WITH updates" in statement.as_string():
            assert cancel_discovery(f.run)
        return value

    monkeypatch.setattr(ProfileSnapshot, "_one", cancel)
    assert f.discover(check, expected="cancelled") == [None]
    assert not read_hypotheses(f.run)
    monkeypatch.setattr(ProfileSnapshot, "_one", original)
    # A tie from agreeing alternatives must not yield a supported rule.
    tie = check.model_copy(update={"alternatives": ["maximum", "latest"]})
    (result,) = f.discover(tie)
    assert result["state"] == "ambiguous" and "prediction" not in result


def test_mixed_units_and_pii_during_scan(
    source: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = Fixture(
        source,
        """
        CREATE TABLE amounts(id int,price int,currency text);
        INSERT INTO amounts VALUES(1,1,'USD'),(2,2,'GBP');
        CREATE TABLE units(id int);
        INSERT INTO units VALUES(1),(2);
    """,
    )
    key = f.side("units", "id")
    amount = f.side("amounts", "id", "price")
    with pytest.raises(ValueError, match="unit"):
        f.discover(Relationship(left=key, right=amount))
    guarded = amount.model_copy(
        update={"unit": None, "unit_column": f.columns["amounts", "currency"]}
    )
    check = Relationship(left=key, right=guarded)
    (result,) = f.discover(check)
    assert result["right"]["amounts"] is None
    original = ProfileSnapshot._one

    def restrict(self: ProfileSnapshot, statement: Any, params: tuple = ()) -> Any:
        result = original(self, statement, params)
        if "WITH lhs" in statement.as_string():
            monkeypatch.setattr(
                profiling, "pii_tagged_column_ids", lambda _: {amount.amount}
            )
        return result

    monkeypatch.setattr(ProfileSnapshot, "_one", restrict)
    ident = submit_discovery(f.profile, requester="test", checks=[check])
    assert execute_discovery(ident) == "failed"
    assert read_findings(ident)[0]["status"] == "withheld"
    assert store().query_read(
        select(s.discovery_comparison.c.observations).where(
            s.discovery_comparison.c.run_id == ident
        )
    ) == [{"observations": None}]
