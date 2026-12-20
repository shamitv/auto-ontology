# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Use SQL operators and record roles to resolve measures in a neutral schema."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import (
    evidence,
    grounding,
    measures,
    pipeline,
    provider,
    review,
)


def collect(path: Path, expression: str) -> dict:
    with closing(sqlite3.connect(path)) as c:
        c.executescript(f"""
        CREATE TABLE plan(id INTEGER PRIMARY KEY, posted_price REAL, size_per_unit TEXT, pending_units INTEGER);
        CREATE TABLE booking(plan_ref INTEGER, posted_price REAL, delta REAL);
        INSERT INTO plan VALUES (1, 10, 'small', 2),(2, 20,'large',3);
        INSERT INTO booking VALUES(1,10,.2),(1,15,.1),(2,19,.1);
        CREATE VIEW payable AS SELECT {expression} AS net FROM booking;
        """)
        tables = []
        for name, kind in c.execute(
            "SELECT name,type FROM sqlite_schema WHERE type IN ('table','view')"
        ):
            cols = c.execute(
                "SELECT name FROM pragma_table_info(?)", (name,)
            ).fetchall()
            tables.append(
                dict(
                    id=name,
                    name=name,
                    table_type=kind,
                    columns=[
                        dict(id=f"{name}{i}", name=k) for i, (k,) in enumerate(cols)
                    ],
                )
            )
    scope = provider.Scope.from_catalog(
        dict(
            database_name="data",
            fingerprint="revision",
            tables=tables,
            links=[dict(child_id="booking0", parent_id="plan0")],
        )
    )
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        return evidence.for_scope(
            provider.SQLiteProvider(db), scope, include_examples=True
        )


@pytest.mark.parametrize(
    ("expression", "scale"),
    [
        ("posted_price*(1-delta)", "fraction"),
        ("posted_price*(1-(delta/100))", "percentage points"),
        ("posted_price-delta", "same unit as minuend"),
        ("posted_price*(1-delta/0)", None),
        ("posted_price*delta", None),
    ],
)
def test_derive_scale_only_from_verified_usage(
    tmp_path: Path, expression: str, scale: str | None
) -> None:
    result = collect(tmp_path / "data.sqlite", expression)
    column = result["booking"]["evidence"]["C2"]
    if scale is None:
        assert "measure" not in column
        return
    assert column["measure"]["unit"] == scale
    assert column["measure"]["uses"][0]["output"]["column_id"] == "payable0"
    facts = pipeline._model_packet(result["booking"])["evidence"]
    assert "column_id" not in json.dumps(facts)
    context = grounding.context(facts)
    suggestion = review._suggestions({"C2": "delta"}, facts, context)["C2"]
    assert not review._problem("C2", suggestion, facts, context)
    weaker = review.Definition(
        text="An amount applied here."
        if scale != "same unit as minuend"
        else "A rate.",
        refs=[],
        basis="inferred",
    )
    assert review._problem("C2", weaker, facts, context)


def test_all_parents_used_does_not_prove_the_recorded_price_was_charged(
    tmp_path: Path,
) -> None:
    result = collect(tmp_path / "data.sqlite", "posted_price-delta")
    parent = pipeline._model_packet(result["plan"])["evidence"]
    line = pipeline._model_packet(result["booking"])["evidence"]
    assert parent["L0"]["parents_without_children"] == 0
    comparison = parent["V0.0"]
    assert (
        comparison["compared"] == 3
        and comparison["mismatched"] == 2
        and comparison["excluded"] == 0
    )
    assert parent["C1"]["measure"]["side"] == "parent record"
    assert line["C1"]["measure"]["side"] == "child record"
    claim = review.Definition(
        text="The posted price a customer paid.", basis="inferred", refs=[]
    )
    assert review._problem("C1", claim, parent, grounding.context(parent))
    assert not review._problem("C1", claim, line, grounding.context(line))
    assert "incoming" in parent["C3"]["measure"]["uncertainty"]
    assert review._problem("C3", claim, parent, grounding.context(parent))


def test_a_reviewer_cannot_remove_the_verified_scale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = collect(tmp_path / "data.sqlite", "posted_price*(1-delta)")
    packet = pipeline._model_packet(result["booking"])
    packet["slots"] = {"C2": "delta"}
    author = review.Author()
    requests = []

    def ask(data, *, review: bool):
        from py_ontology.documentation.review import Definition, Verdict

        requests.append(data)
        if review:
            return {
                "C2": Verdict(
                    text="Adjustment applied here.",
                    basis="inferred",
                    refs=[],
                    decision="revise",
                    issue="Shorter.",
                )
            }
        return {
            "C2": Definition(
                text="Adjustment as a fraction.", basis="inferred", refs=[]
            )
        }

    monkeypatch.setattr(author, "ask", ask)
    entry = review.describe(author, packet)["C2"]
    assert entry["status"] == "withheld"
    assert len(requests) == 3
    assert all(q["evidence"]["C2"]["measure"]["unit"] == "fraction" for q in requests)
    assert author.usage["blocked_revisions"] == 2


@pytest.mark.parametrize("stock", ["on_hand_qty", "QtyInStock", "reserved_qty", None])
def test_distinguish_stored_quantities_without_guessing_direction(
    stock: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    clarification = "Confirm whether this represents supply or demand."
    facts = {
        "T": {"table": "Parts"},
        "C0": dict(
            field="ordered_qty",
            coverage="full",
            nonnegative=True,
            measure={"role": "quantity", "uncertainty": clarification},
        ),
        "C1": dict(
            field=stock or "on_hand_qty",
            coverage="full",
            withheld=not stock,
            measure={"role": "quantity"},
        ),
    }

    # Keep the two bindings separate even across model batch boundaries.
    def batch(*args: object) -> dict:
        return {"C0": dict(text="Quantity promised to buyers.", status="reviewed")}

    monkeypatch.setattr(review, "_batch", batch)
    packet = dict(slots={"C0": "ordered_qty"}, evidence=facts)
    item = review.describe(review.Author(), packet)["C0"]
    assert item["status"] == item["basis"] == "unresolved"
    assert item["issue"] == clarification
    assert "buyers" not in item["text"]
    if stock in {"on_hand_qty", "QtyInStock"}:
        assert "separately from stock on hand" in item["text"]
        assert item["text"].endswith(clarification)
        assert item["refs"] == ["C0", "C1"]
    else:
        assert item["text"] == clarification and item["refs"] == ["C0"]


@pytest.mark.parametrize(
    "pending,available",
    [
        ("QtyPending", "StockCount"),
        ("quantity_on_order", "units_in_stock"),
        ("CountReserved", "quantity_on_hand"),
        ("ordered_qty", "QtyInStock"),
    ],
)
def test_quantity_roles_from_sqlite_profiles(
    pending: str, available: str, tmp_path: Path
) -> None:
    path = tmp_path / "parts.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(f"""
            CREATE TABLE parts({pending} INTEGER, {available} INTEGER,
                               qty_reserved_at INTEGER, pending_qty_code INTEGER);
            INSERT INTO parts VALUES (2, 10, 900, 42), (0, 9, 1000, 41);
        """)
    names = [pending, available, "qty_reserved_at", "pending_qty_code"]
    scope = provider.Scope.from_catalog(
        dict(
            database_name="parts",
            fingerprint="rev",
            links=[],
            tables=[
                dict(id="p", name="parts", columns=[dict(name=n, id=n) for n in names])
            ],
        )
    )
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        observations = evidence.for_scope(
            provider.SQLiteProvider(source), scope, include_examples=True
        )
    facts = pipeline._model_packet(observations["p"])["evidence"]
    assert "incoming" in facts["C0"]["measure"]["uncertainty"]
    assert facts["C1"]["measure"]["role"] == "quantity"
    assert "measure" not in facts["C2"] and "measure" not in facts["C3"]
    text, refs = measures.pending_quantity("C0", facts)
    assert "stock on hand" in text and refs == ["C1"]


def test_compared_prices_explain_the_record_even_for_plural_tables(
    tmp_path: Path,
) -> None:
    packet = collect(tmp_path / "data.sqlite", "posted_price-delta")
    facts = pipeline._model_packet(packet["booking"])["evidence"]
    field = facts["C1"]
    comparison = field["measure"]["comparisons"][0]
    link = facts[comparison]["via"]
    edge = facts[link]
    edge["parent"] = "RateCards"
    for table in ("ReservationEntries", "reservation_entry"):
        facts["T"]["table"] = edge["child"] = table
        suggested = measures.guidance("C1", facts)
        assert (
            suggested["text"]
            == "Posted price recorded on this reservation entry record for the associated rate card."
        )
        assert suggested["refs"] == ["C1", comparison, link]
        proposal = review.Definition(**suggested, basis="inferred")
        assert not review._problem("C1", proposal, facts, grounding.context(facts))
    vague = "Posted price recorded in the reservation entry table."
    assert measures.problem("C1", vague, facts)
    assert not measures.problem("C1", "The posted price for one reservation.", facts)
    for modifier in (
        dict(view_link=True),
        dict(matched_child_rows=1),
        dict(parent="unsafe<label>"),
    ):
        changed = {**facts, link: {**edge, **modifier}}
        safe = measures.guidance("C1", changed)
        assert safe["text"] == "Posted price recorded on this reservation entry record."
        assert safe["refs"] == ["C1", comparison]
