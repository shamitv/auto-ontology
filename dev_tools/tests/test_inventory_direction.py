# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check stock direction using separate inventory and transaction records."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import (
    evidence,
    inventory,
    measures,
    pipeline,
    provider,
    review,
)


def _collect(
    path: Path,
    *,
    examples: bool = False,
    change: str = "",
    pending: str = "ordered_qty",
    method: str = "declared",
) -> dict:
    # Place stock and its threshold in different dictionary batches.
    fillers = [f"label{i}" for i in range(8)]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(f"""
        CREATE TABLE Vendors (code INTEGER PRIMARY KEY);
        INSERT INTO Vendors VALUES (1),(2);
        CREATE TABLE Supplies (
            part INTEGER PRIMARY KEY,
            vendor_code INTEGER REFERENCES Vendors(code),
            on_hand_qty INTEGER, {", ".join(fillers)},
            {pending} INTEGER, restock_point INTEGER
        );
        """)
        db.executemany(
            f"INSERT INTO Supplies (vendor_code,on_hand_qty,{pending},restock_point) VALUES (?,?,?,?)",
            [(1, 4, 8, 9), (2, 1, 6, 7), (2, 13, 0, 8), (1, 9, 0, 9)] * 6
            + [(2, 0, 0, 5), (1, 3, 1, 6)],
        )
        if change:
            db.executescript(change)
        tables = []
        links = []
        for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"):
            for parent, local, remote in db.execute(
                'SELECT "table","from","to" FROM pragma_foreign_key_list(?)', (name,)
            ):
                links.append(
                    dict(
                        child_id=name + "." + local,
                        parent_id=parent + "." + remote,
                        method=method,
                    )
                )
            fields = db.execute(
                "SELECT name, pk FROM pragma_table_info(?)", (name,)
            ).fetchall()
            tables.append(
                dict(
                    id=name,
                    name=name,
                    pk=[n for n, k in fields if k],
                    columns=[dict(id=name + "." + n, name=n) for n, k in fields],
                )
            )
    scope = provider.Scope.from_catalog(
        dict(
            database_name=path.stem,
            fingerprint="synthetic",
            tables=tables,
            links=links,
        )
    )
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        return evidence.for_scope(
            provider.SQLiteProvider(db), scope, include_examples=examples
        )["Supplies"]


@pytest.mark.parametrize("examples", [False, True])
def test_replenishment_association_is_scoped_and_keeps_exceptions(
    tmp_path: Path, examples: bool
) -> None:
    packet = _collect(tmp_path / "depot.sqlite", examples=examples)
    facts = pipeline._model_packet(packet)["evidence"]
    observation = facts["C11"]["replenishment"]
    assert observation["positive_only_below_threshold"]
    assert observation["most_shortages_have_orders"]
    assert observation["adding_ordered_quantity_usually_covers_shortfall"]
    assert observation["via"] == "L0"
    assert facts[observation["stock"]]["field"] == "on_hand_qty"
    assert facts[observation["threshold"]]["field"] == "restock_point"
    if examples:
        assert observation["positive_orders"] == 13
        assert observation["shortfalls_covered"] == 12
        assert observation["below_threshold"] == 14
        assert observation["sufficient_at_positive_threshold"] == 12
    else:
        assert "positive_orders" not in observation
        assert "shortfalls_covered" not in observation


@pytest.mark.parametrize(
    "options",
    [
        {"change": "UPDATE Supplies SET ordered_qty=8 WHERE part=3"},
        {"change": "UPDATE Supplies SET ordered_qty=1 WHERE ordered_qty>0"},
        {"change": "UPDATE Supplies SET restock_point=0 WHERE ordered_qty=0"},
        {"change": "UPDATE Supplies SET vendor_code=NULL WHERE part=1"},
        {"change": "UPDATE Supplies SET vendor_code=9 WHERE part=1"},
        {"change": "UPDATE Supplies SET on_hand_qty=NULL WHERE part=1"},
        {"change": "UPDATE Supplies SET ordered_qty=-4 WHERE part=1"},
        {"change": "UPDATE Supplies SET ordered_qty=1.5 WHERE part=1"},
        {"change": "DELETE FROM Supplies WHERE part>10"},
        {"change": "ALTER TABLE Supplies ADD COLUMN reorder_threshold INTEGER"},
        {"change": "ALTER TABLE Supplies ADD COLUMN qty_reserved INTEGER"},
        {"change": "ALTER TABLE Supplies ADD COLUMN stock_uom TEXT"},
        {"change": "ALTER TABLE Supplies ADD COLUMN buyer_id INTEGER"},
        {"change": "ALTER TABLE Supplies ADD COLUMN back_order_qty INTEGER"},
        {
            "change": "ALTER TABLE Supplies ADD COLUMN second_vendor TEXT REFERENCES Vendors(code); UPDATE Supplies SET second_vendor='x'"
        },
        {"method": "inferred"},
        {"pending": "pending_units"},
        {"pending": "count_reserved"},
        {"pending": "ordered_qty_code"},
    ],
)
def test_incomplete_or_competing_signal_never_proves_supply(
    tmp_path: Path, options: dict
) -> None:
    packet = _collect(tmp_path / "depot.sqlite", examples=True, **options)
    assert "replenishment" not in packet["evidence"]["C11"]


@pytest.mark.parametrize("sparse", [False, True])
def test_corresponding_transaction_totals_block_direction_even_with_missing_groups(
    tmp_path: Path, sparse: bool
) -> None:
    change = """
        CREATE TABLE Requests(part INTEGER REFERENCES Supplies(part), qty INTEGER);
        INSERT INTO Requests SELECT part, ordered_qty FROM Supplies
    """
    if sparse:
        change += " WHERE ordered_qty > 0"
    facts = _collect(tmp_path / "depot.sqlite", change=change)["evidence"]
    totals = [
        r
        for k, r in facts.items()
        if k.startswith("R") and r["parent_measure"] == "ordered_qty"
    ]
    assert len(totals) == 1
    assert totals[0]["status"] == ("insufficient" if sparse else "ambiguous")
    assert "replenishment" not in facts["C11"]


def test_truncated_comparison_space_does_not_count_as_negative_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from py_ontology.documentation import rules

    monkeypatch.setattr(rules, "_MAX_WORK", 0)
    change = """
        CREATE TABLE Requests(part INTEGER REFERENCES Supplies(part), qty INTEGER);
        INSERT INTO Requests SELECT part, ordered_qty FROM Supplies;
    """
    facts = _collect(tmp_path / "depot.sqlite", change=change)["evidence"]
    assert "replenishment" not in facts["C11"]


@pytest.mark.parametrize(
    ("judgment", "accepted"),
    [
        ({"direction": "inbound", "claim": "qualified"}, True),
        ({"direction": "outbound", "claim": "qualified"}, False),
        ({"direction": "unknown", "claim": "qualified"}, False),
        ({"direction": "inbound", "claim": "overstated"}, False),
        ({"direction": "inbound", "claim": "unsupported"}, False),
        ({"direction": "inbound", "claim": "qualified", "text": "replacement"}, False),
        (True, False),
        (None, False),
    ],
)
def test_only_a_supported_qualified_inference_can_proceed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    judgment: object,
    accepted: bool,
) -> None:
    packet = pipeline._model_packet(_collect(tmp_path / "depot.sqlite", examples=True))
    model = Mock()
    model.invoke.return_value = SimpleNamespace(
        content=json.dumps({"C11": judgment}), usage_metadata={}
    )
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    other = []

    def batch(author: review.Author, slots: dict, facts: dict, scope: dict) -> dict:
        other.extend(slots)
        return {s: dict(text="Other role", status="reviewed") for s in slots}

    monkeypatch.setattr(review, "_batch", batch)
    result = review.describe(review.Author(), packet)
    assert set(result) == packet["slots"].keys()
    assert "C11" not in other
    model.invoke.assert_called_once()
    system, message = model.invoke.call_args.args[0]
    assert system.content == inventory.REVIEW
    assert "all_value_counts" not in message.content and "range" not in message.content
    request = json.loads(message.content)
    assert set(request["evidence"]) == {"T", "C11", "C12", "C2", "L0"}
    assert request["draft"]["C11"]["text"] == inventory.DESCRIPTION
    assert request["slots"] == {"C11": "ordered_qty"}
    row = result["C11"]
    assert row["refs"] == ["C11", "C2", "C12", "L0"]
    if accepted:
        assert row["status"] == "reviewed" and row["basis"] == "inferred"
        assert "likely" in row["text"] and "sales" in row["text"]
        assert "Confirm" in row["issue"]
    else:
        assert row["status"] == row["basis"] == "unresolved"
        assert inventory.QUESTION in row["text"] and "likely" not in row["text"]


def test_review_budget_and_local_claim_limits(tmp_path: Path) -> None:
    facts = pipeline._model_packet(_collect(tmp_path / "depot.sqlite"))["evidence"]
    author = review.Author(calls_left=0)
    row = review._review_inventory(author, "C11", facts)
    assert row["status"] == "unresolved" and author.usage["budget_gaps"] == 1
    for text in (
        "Units automatically ordered from a vendor when supplies are low.",
        "Units ordered by customers and awaiting delivery.",
        inventory.DESCRIPTION.replace("likely ", ""),
    ):
        assert measures.problem("C11", text, facts)


@pytest.mark.parametrize("accepted", [False, True])
def test_owner_warning_follows_the_review_and_its_projection(
    tmp_path: Path, accepted: bool
) -> None:
    from py_ontology.documentation import concepts

    packet = _collect(tmp_path / "depot.sqlite")
    facts = packet["evidence"]
    target = "Supplies.ordered_qty"
    proposal = dict(
        target_id=target,
        stale=False,
        basis="inferred" if accepted else "unresolved",
        status="reviewed" if accepted else "unresolved",
        text=inventory.DESCRIPTION if accepted else inventory.QUESTION,
        refs=["C11", "C2", "C12", "L0"],
    )
    inventory.record_review(facts["C11"], proposal, set())
    origin = {target} if accepted else set()
    projected = dict(status="reviewed", _role_source=target)
    view_field = dict(measure=dict(uncertainty=inventory.QUESTION))
    inventory.record_review(view_field, projected, origin)
    expected = inventory.CAUTION if accepted else inventory.QUESTION
    assert view_field["measure"]["uncertainty"] == expected
    raw = dict(
        database_id="supplies",
        database_name="supplies",
        fingerprint="snapshot",
        tables=[
            dict(
                id="item",
                name="Supplies",
                columns=[
                    dict(id="Supplies." + n, name=n)
                    for n in packet["slots"].values()
                    if n
                ],
            ),
            dict(id="party", name="Vendors", columns=[dict(id="vendor", name="code")]),
        ],
        links=[
            dict(child_id="Supplies.vendor_code", parent_id="vendor", method="declared")
        ],
    )
    batches = [dict(table_id="item", evidence=facts, proposals=[proposal])]
    (draft,) = concepts.candidates(raw, batches)
    assert draft["status"] == proposal["status"]
    assert draft["evidence"]["warnings"][0] == expected
    assert [p["role"] for p in draft["payload"]["links"]] == ["recorded_in"]
    if accepted:
        assert draft["evidence"]["replenishment"]["stock"] == "on_hand_qty"
        assert set(draft["dependencies"]) == {
            "item",
            target,
            "party",
            "vendor",
            "Supplies.vendor_code",
            "Supplies.on_hand_qty",
            "Supplies.restock_point",
        }
        proposal["refs"].remove("L0")
        (ungrounded,) = concepts.candidates(raw, batches)
        assert ungrounded["status"] == "unresolved"
    else:
        assert "replenishment" not in draft["evidence"]
