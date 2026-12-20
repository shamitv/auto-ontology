# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check stock direction using separate inventory and transaction records."""

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import evidence, pipeline, provider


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
        for name in ("Vendors", "Supplies"):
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
            links=[
                dict(
                    child_id="Supplies.vendor_code",
                    parent_id="Vendors.code",
                    method=method,
                )
            ],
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
