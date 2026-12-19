# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""The review queue and published relationships have different lifetimes."""

from pathlib import Path

import pytest
from sqlalchemy import select

from auto_ontology.dal import profiling, relationship_reviews as reviews, schema as s
from auto_ontology.dal.session import store, write_transaction
from py_ontology._storage import open_storage


def _seed() -> list[dict]:
    write = store().query_write
    write(s.catalog_database.insert().values(id="db", name="shop"))
    write(s.catalog_schema.insert().values(id="main", name="main", database_id="db"))
    items = []
    for table in ("orders", "people", "products", "places"):
        write(s.catalog_table.insert().values(id=table, name=table, schema_id="main"))
        write(s.catalog_column.insert().values(id=table, name="key", table_id=table))
        if table == "orders":
            continue
        write(
            s.column_attribute.insert().values(
                id=table,
                name="key",
                source_column="key",
                term_name=table,
                table_id=table,
            )
        )
        write(
            s.column__has_attribute.insert().values(attribute_id=table, column_id=table)
        )
        items.append(
            dict(
                attribute_id=table,
                schema_name="main",
                table_name=table,
                column_name="key",
                non_null=10,
                matched=10,
                joined=10,
                unique=True,
                distinct_values=4,
                reason="Multiple matches",
                sample_values=["private"],
            )
        )
    return items


def _read() -> dict:
    (row,) = reviews.list_reviews("shop")
    return row


def _edges() -> list[str]:
    return [
        row["attribute_id"] for row in store().query_read(select(s.column__semantic_fk))
    ]


def _decide(
    items: list[dict], version: str, action: str = "approve", attribute: str = "people"
) -> None:
    reviews.decide(
        "shop",
        "orders",
        attribute,
        version=version,
        actor="owner",
        action=action,
        recheck=lambda: items,
    )


def test_approve_reject_restart_and_refresh(tmp_path: Path) -> None:
    with open_storage(tmp_path):
        items = _seed()
        assert reviews.replace_candidates("shop", "orders", []) is None
        assert reviews.replace_candidates("shop", "orders", items) == ""
        assert reviews.has_review("shop", "orders")
        assert not reviews.has_review("other", "orders")
        assert not reviews.list_reviews("other")
        first = _read()
        assert "private" not in str(first)
        assert not _edges()
        _decide(items, first["version"], "reject", "products")
        assert not _edges()
        with pytest.raises(reviews.Conflict):
            _decide(items, first["version"])
        second = _read()
        assert [i["status"] for i in second["candidates"]] == [
            "pending",
            "rejected",
            "pending",
        ]
        with pytest.raises(reviews.Conflict):
            _decide(items, second["version"], attribute="products")
        _decide(items, second["version"])
        assert _edges() == ["people"]
    with open_storage(tmp_path):
        assert (
            reviews.replace_candidates("shop", "orders", list(reversed(items)))
            == "people"
        )
        row = _read()
        assert [i["status"] for i in row["candidates"]] == [
            "approved",
            "rejected",
            "superseded",
        ]
        assert _edges() == ["people"]
        assert [e["action"] for e in row["history"]] == ["reject", "approve"]
        assert (
            reviews.replace_candidates(
                "shop", "orders", [dict(i, matched=8, joined=8) for i in items]
            )
            == ""
        )
        assert not _edges()
        assert [i["status"] for i in _read()["candidates"]] == [
            "pending",
            "rejected",
            "pending",
        ]
        assert _read()["history"] == row["history"]


def test_recheck_entire_set_and_races(local) -> None:
    items = _seed()
    reviews.replace_candidates("shop", "orders", items)
    old = _read()["version"]
    changed = [*items[:2], dict(items[2], unique=False, joined=13)]
    with pytest.raises(reviews.Conflict, match="evidence changed"):
        _decide(changed, old)
    assert not _edges()
    new = _read()
    assert new["version"] != old
    assert not new["candidates"][2]["can_approve"]
    with pytest.raises(reviews.Conflict, match="unique"):
        _decide(changed, new["version"], attribute="places")

    def concurrent() -> list[dict]:
        _decide(changed, new["version"], "reject", "products")
        return changed

    with pytest.raises(reviews.Conflict):
        reviews.decide(
            "shop",
            "orders",
            "people",
            version=new["version"],
            actor="other",
            action="approve",
            recheck=concurrent,
        )
    assert not _edges()
    assert len(_read()["history"]) == 1
    with write_transaction():
        profiling.invalidate_scope("shop")
    assert not reviews.list_reviews("shop")


def test_preserve_existing_links(local) -> None:
    items = _seed()
    reviews.replace_candidates("shop", "orders", items)
    store().query_write(
        s.column__semantic_fk.insert().values(
            column_id="orders", attribute_id="places", method="declared"
        )
    )
    with pytest.raises(reviews.Conflict, match="already"):
        _decide(items, _read()["version"])
    assert _edges() == ["places"]
    assert not _read()["history"]
    store().query_write(s.catalog_database.delete())
    assert not store().query_read(select(reviews.queue))
