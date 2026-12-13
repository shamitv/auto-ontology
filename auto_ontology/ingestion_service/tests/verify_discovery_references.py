# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Opt-in SQLTerrain checks. Only catalog bindings are sent to discovery."""

import pytest

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.ingestion_service.discovery.checks import (
    Experiment,
    Key,
    Overlap,
    Relationship,
)
from .test_discovery import Fixture
from .verify_profiling_references import _reference


def test_identity_join_and_feeds(monkeypatch: pytest.MonkeyPatch) -> None:
    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        account = "customer_account"
        web = "web_order_line"
        ship = "outbound_shipment_line"
        a, b = "regional_pos_feed_file_line", "regional_pos_stream_line"
        f = Fixture(db, schema="warehouse", only=[account, web, ship, a, b])
        event = "source_id store_id till_no trading_date receipt_no line_no"
        payload = "local_item_code quantity line_amount discount_amount"
        k = Key(
            table=f.tables[account],
            columns=f.cols(account, "customer_no"),
            qualifiers=f.cols(account, "source_id"),
            role="local_account",
        )
        identity, web_join, feed = f.discover(
            k,
            Relationship(
                left=f.side(ship, "web_order_id order_line_no"),
                right=f.side(web, "web_order_id line_no", "net_merchandise_amount"),
            ),
            Overlap(
                left=f.side(a, event),
                right=f.side(b, event),
                left_payload=f.cols(a, payload),
                right_payload=f.cols(b, payload),
            ),
        )
        assert identity["candidates"][0]["collisions"] > 0
        assert identity["minimal"] == [k.columns + k.qualifiers]
        assert web_join["left"]["coverage"] == 1 and web_join["right"]["multiple"] > 0
        assert float(web_join["right"]["amounts"]["repeated"]) > 0
        assert feed["agreeing_keys"] > 0 and feed["conflicts"] == 0


def test_original_and_acquired_tills(monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.ingestion_service.discovery.checks import History, Allocation
    from auto_ontology.ingestion_service.discovery import read_hypotheses
    from decimal import Decimal

    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        a, b, tax = "store_sale_line", "store_receipt_tender", "store_receipt_tax"
        f = Fixture(db, schema="warehouse", only=[a, b, tax])
        grain = "source_id store_id till_no trading_date receipt_no"
        data, allocation = f.discover(
            History(
                left=f.side(a, grain, "line_amount"),
                right=f.side(b, grain, "settled_amount"),
                day=f.columns[a, "trading_date"],
                issuer=f.columns[a, "source_id"],
                adjustment=f.columns[a, "discount_amount"],
                right_deduction=f.columns[b, "change_amount"],
                subtract=f.side(tax, grain, "tax_amount"),
                time_basis="trading",
            ),
            Allocation(
                left=f.side(a, grain, "line_amount"),
                right=f.side(b, grain, "settled_amount"),
                right_deduction=f.columns[b, "change_amount"],
                subtract=f.side(tax, grain, "tax_amount"),
                line_id=f.columns[a, "line_no"],
                discount=f.columns[a, "discount_amount"],
                constraint_ref="non-negative line discount up to line amount",
            ),
        )
        assert (
            allocation["state"] == "ambiguous" and allocation["basket"] == "supported"
        ), allocation
        witnesses = read_hypotheses(f.run)
        assert len(witnesses) == 2
        assert all(
            sum(map(Decimal, r["formula"]["line_discounts"]))
            == Decimal(allocation["unallocated"])
            for r in witnesses
        )
        assert data["controls"] > 0
        spans = data["spans"]
        assert spans and len({s["segment"] for s in spans}) == 2, data
        assert any(s["previous_support"] for s in spans)
        assert {s["reading"] for s in spans} >= {"original", "subtract"}


def test_temporal_sqlterrain(monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.ingestion_service.discovery.checks import (
        Effective,
        Calendar,
        Replay,
    )

    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        a, b = "loyalty_tier_assessment", "customer_tier_history"
        imp, mapping = "source_item_import", "product_mapping"
        msg, arrival = "supplier_shipment_update", "supplier_shipment_update_arrival"
        loc, stock = "location", "store_inventory_daily"
        f = Fixture(
            db, schema="warehouse", only=[a, b, imp, mapping, msg, arrival, loc, stock]
        )
        c = f.columns
        loyalty, imports, replay, feed = f.discover(
            Effective(
                left=f.side(a, "source_id customer_no"),
                right=f.side(b, "source_id customer_no"),
                event_time=c[a, "assessed_at"],
                start=c[b, "valid_from"],
                end=c[b, "valid_to"],
                observed=c[a, "observed_tier"],
                expected=c[b, "tier_name"],
            ),
            Effective(
                left=f.side(imp, "source_id local_item_code"),
                right=f.side(mapping, "source_id local_item_code"),
                event_time=c[imp, "imported_at"],
                start=c[mapping, "valid_from"],
                end=c[mapping, "valid_to"],
                observed=c[imp, "sku"],
                expected=c[mapping, "sku"],
                time_basis="utc_day",
            ),
            Replay(
                left=f.side(msg, "source_id message_id"),
                right=f.side(arrival, "source_id message_id"),
                stream=f.cols(msg, "source_id order_id order_line_no"),
                sequence=c[msg, "update_no"],
                arrived_at=c[arrival, "arrived_at"],
            ),
            Calendar(
                left=f.side(loc, "location_id"),
                right=f.side(stock, "store_id"),
                feed_start=c[loc, "stock_feed_from"],
                feed_end=c[loc, "closed_on"],
                day=c[stock, "trading_date"],
                since="2016-01-01",
                through="2025-12-31",
                cadence_ref="analyst guide v1.2",
            ),
        )
        assert loyalty["single"] > 0 and not loyalty["multiple"], loyalty
        assert imports["uncovered"] > 0, imports
        assert replay["replays"] > 0, replay
        assert feed["missing"] > 0, feed


def test_business_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.ingestion_service.discovery.checks import (
        Inventory,
        Promotion,
        Reconcile,
    )

    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        sale, promo = "store_sale_line", "store_sale_line_promotion"
        stock, moves, lots = "store_inventory_daily", "stock_movement", "stock_lot"
        reserve, pickup = "web_order_reservation", "web_order_pickup"
        web, returns = "web_order_line", "return_line"
        payment, settle = "refund_payment_instruction", "refund_settlement"
        journal = "ledger_line"
        f = Fixture(
            db,
            schema="warehouse",
            only=[
                sale,
                promo,
                stock,
                moves,
                lots,
                reserve,
                pickup,
                web,
                returns,
                payment,
                settle,
                journal,
            ],
        )
        c = f.columns
        grain = "source_id store_id till_no trading_date receipt_no line_no"
        zone = db.execute("SELECT DISTINCT time_zone FROM warehouse.location").iloc[
            0, 0
        ]
        promos, inventory, partial, issues, cross, refund, ledger = f.discover(
            Promotion(
                left=f.side(sale, grain, "discount_amount"),
                right=f.side(promo, grain),
                code=c[promo, "promotion_code"],
                explicit_none="NONE",
            ),
            Inventory(
                left=f.side(stock, "store_id sku", "on_hand_qty", "each"),
                right=f.side(moves, "location_id lot_id", "quantity_delta", "each"),
                mapping=f.side(lots, "lot_id"),
                mapped_id=c[lots, "sku"],
                close_day=c[stock, "trading_date"],
                movement_time=c[moves, "occurred_at"],
                zone=zone,
            ),
            Reconcile(
                left=f.side(reserve, "reservation_id", "reserved_qty", "each"),
                right=f.side(pickup, "reservation_id", "picked_up_qty", "each"),
            ),
            Reconcile(
                left=f.side(pickup, "stock_movement_id", "picked_up_qty", "each"),
                right=f.side(moves, "movement_id", "quantity_delta", "each"),
                reverse_right=True,
            ),
            Relationship(
                left=f.side(returns, "web_order_id web_order_line_no"),
                right=f.side(web, "web_order_id line_no"),
            ),
            Reconcile(
                left=f.side(payment, "instruction_id", "payment_amount"),
                right=f.side(settle, "instruction_id", "settled_amount"),
                left_date=c[payment, "instructed_at"],
                right_date=c[settle, "settled_at"],
                time_basis="settlement",
            ),
            Reconcile(
                left=f.side(journal, "entry_id", "debit_amount"),
                right=f.side(journal, "entry_id", "credit_amount"),
                time_basis="posting",
            ),
        )
        assert {"blank", "explicit_none", "named", "absent"} <= promos.keys()
        assert inventory["eligible"] > 0 and inventory["gaps"] > 0, inventory
        assert partial["missing_right"] + partial["violations"] > 0, partial
        assert issues["eligible"] > 0 and issues["violations"] == 0, issues
        assert cross["left"]["matched"] > 0
        assert refund["eligible"] > 0 and ledger["eligible"] > 0


def _independent_errors(path: str) -> dict[str, int]:
    """Cross-check final scores in SQLite without feeding answers to the worker."""
    from contextlib import closing
    from pathlib import Path
    import sqlite3

    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        rows = conn.execute("""
            WITH messages AS (
                SELECT *,row_number() OVER (
                    PARTITION BY order_id,order_line_no ORDER BY update_no DESC
                ) AS reverse_position FROM supplier_shipment_update
            ), predictions AS (
                SELECT order_id,order_line_no,source_id,substr(min(reported_at),1,7) AS period,
                    sum(reported_qty) AS total,
                    max(CASE WHEN reverse_position=1 THEN reported_qty END) AS latest
                FROM messages GROUP BY order_id,order_line_no,source_id
            ), actual AS (
                SELECT order_id,order_line_no,sum(received_qty) AS received
                FROM goods_receipt_line GROUP BY order_id,order_line_no
            ), cases AS (
                SELECT source_id,period,total,latest,received,line_status
                FROM predictions p LEFT JOIN actual USING(order_id,order_line_no)
                JOIN purchase_order_line l ON p.order_id=l.order_id AND p.order_line_no=l.line_no
            ) SELECT sum(total<>received),sum(latest<>received)
            FROM cases WHERE line_status='closed' AND (source_id,period) IN (
                SELECT source_id,period FROM cases WHERE line_status='open'
            )
        """).fetchone()
    return dict(zip(("sum", "latest"), rows, strict=True))


def shipment_experiment(db: PostgresDatabase) -> tuple[Fixture, Experiment]:
    a, b, p = (
        "supplier_shipment_update",
        "goods_receipt_line",
        "purchase_order_line",
    )
    f = Fixture(db, schema="warehouse", only=[a, b, p])
    c = f.columns
    experiment = Experiment(
        left=f.side(a, "order_id order_line_no", "reported_qty", "each"),
        right=f.side(b, "order_id order_line_no", "received_qty", "each"),
        population=f.side(p, "order_id line_no"),
        status=c[p, "line_status"],
        completed="closed",
        target_status="open",
        cohort="target_month",
        event_date=c[a, "reported_at"],
        issuer=c[a, "source_id"],
        sequence=c[a, "update_no"],
        message=f.cols(a, "source_id message_id"),
        independence_ref="Analyst guide, destination check-in",
    )
    return f, experiment


def test_paired_receiving_history(monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    from auto_ontology.ingestion_service.discovery import read_hypotheses

    outcomes = set()
    for key in ("PROFILE_TEST_SQLTERRAIN_DSN", "PROFILE_TEST_PAIRED_DSN"):
        if key not in os.environ:
            pytest.skip("A second independent warehouse is required")
        with _reference(key, monkeypatch) as db:
            f, experiment = shipment_experiment(db)
            (data,) = f.discover(experiment)
            assert data["state"] == "supported" and data["prediction"] is not None, data
            outcomes.add(data["operation"])
            if path := os.environ.get(key.removesuffix("_DSN") + "_SQLITE"):
                assert {
                    h["formula"]["operation"]: h["evidence"]["violations"]
                    for h in read_hypotheses(f.run)
                } == _independent_errors(path)
    assert outcomes == {"sum", "latest"}
