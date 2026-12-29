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
    write(s.catalog_database.insert().values(id="db", name="shop", dialect="sqlite"))
    write(s.catalog_schema.insert().values(id="main", name="main", database_id="db"))
    items = []
    for table in ("orders", "people", "products", "places"):
        write(s.catalog_table.insert().values(id=table, name=table, schema_id="main"))
        write(
            s.catalog_column.insert().values(
                id=table,
                name="key",
                table_id=table,
                data_type="INTEGER",
                is_unique=table != "orders",
            )
        )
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
                column_id=table,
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


@pytest.mark.parametrize("change", ["owner", "declaration"])
def test_approval_rejects_a_stale_probe(local, change: str) -> None:
    items = _seed()
    reviews.replace_candidates("shop", "orders", items)
    version = _read()["version"]
    # The source check finished before the catalog changed. Even the same
    # attribute ID and row counts cannot authorize a different relationship.
    if change == "owner":
        links = s.column__has_attribute
        store().query_write(
            links.update()
            .where(links.c.attribute_id == "people")
            .values(column_id="places")
        )
    else:
        store().query_write(
            s.column__foreign_key.insert().values(
                source_column_id="orders", target_column_id="places"
            )
        )
    with pytest.raises(reviews.Conflict, match="no longer eligible"):
        _decide(items, version)
    assert not _edges()
    assert not _read()["history"]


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


def test_upgrade_preserves_previous_links_and_does_not_enroll_source(
    tmp_path: Path,
) -> None:
    from auto_ontology.dal import local_migrations, session
    from auto_ontology.semantic import local_relationships

    edges = s.column__semantic_fk
    with session.local_store(tmp_path / "ontology.sqlite3") as engine:
        local_migrations.upgrade(engine, "local_006_settings")
        _seed()
        store().query_write(
            edges.insert().values(
                column_id="orders",
                attribute_id="people",
                method="meaning_judged",
                use_in_join_paths=False,
                rationale="Existing decision",
            )
        )
        before = store().query_read(select(edges))
    with open_storage(tmp_path):
        local_relationships.register_new_source("shop")
        assert not local_relationships.enabled("shop")
        assert not reviews.list_reviews("shop")
        assert store().query_read(select(edges)) == before


def test_admin_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3
    from contextlib import closing
    from fastapi.testclient import TestClient
    from auto_ontology.connectors.registry import local_connectors
    from auto_ontology.semantic import local_relationships
    from dev_tools.tests.test_local_web import OWNER, PASSWORD, invite_viewer, login
    from py_ontology import _runtime
    from py_ontology._server import create_app
    from py_ontology._sources import Source
    from py_ontology.web.accounts import bootstrap

    db = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript("""
            CREATE TABLE orders (key INTEGER);
            INSERT INTO orders VALUES (1),(2),(3),(4),(1),(2),(3),(4),(1),(2),(NULL);
            CREATE TABLE people (key INTEGER);
            INSERT INTO people VALUES (1),(2),(3),(4);
            CREATE TABLE places AS SELECT * FROM people;
            CREATE TABLE products AS SELECT * FROM people;
        """)
    source = Source.startup(f"sqlite://{db}")
    monkeypatch.setattr(_runtime, "_sources", {"shop": source})
    directory = tmp_path / "instance"
    directory.mkdir()
    path = "/api/semantic-compilation/relationship-reviews"
    listing = path + "?database_name=shop"
    with open_storage(directory), TestClient(create_app()) as client:
        local_relationships.register_new_source("shop")
        _seed()
        with closing(source.open()) as connector, local_connectors([connector]):
            assert connector.execute("PRAGMA query_only").iloc[0, 0] == 1
            assert local_relationships.discover("shop", frozenset()) == 0
        assert not _edges()
        bootstrap(OWNER, PASSWORD)
        assert client.get(listing).status_code == 401
        owner = login(client)
        viewer = invite_viewer(client)
        with TestClient(client.app) as other:
            login(other, viewer)
            assert other.get(listing).status_code == 403
            assert other.post(path, json={}).status_code == 403

        response = client.get(listing)
        assert response.status_code == 200, response.text
        assert "private" not in response.text and str(db) not in response.text
        row = response.json()[0]
        assert len(row["candidates"]) == 3
        assert all(item["can_approve"] for item in row["candidates"])
        payload = dict(
            database_name="shop",
            child_id="orders",
            version=row["version"],
            attribute_id="products",
            action="reject",
        )
        assert (
            client.post(
                path, json=payload, headers={"X-CSRF-Token": "wrong"}
            ).status_code
            == 403
        )
        assert client.post(path, json={**payload, "actor": "forged"}).status_code == 422
        assert client.post(path, json=payload).status_code == 200
        assert not _edges()
        assert client.post(path, json=payload).status_code == 409
        payload.update(
            attribute_id="people", action="approve", version=_read()["version"]
        )
        # Source-only drift in a different parent still invalidates the choice.
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO places VALUES (1)")
        assert client.post(path, json=payload).status_code == 409
        assert not _edges()
        places = next(i for i in _read()["candidates"] if i["attribute_id"] == "places")
        assert not places["can_approve"] and places["joined"] == 13
        payload.update(version=client.get(listing).json()[0]["version"])
        assert client.post(path, json=payload).status_code == 200
        saved = client.get(listing).json()[0]
        assert saved["history"][-1]["actor"] == owner
        assert _edges() == ["people"]
    with (
        open_storage(directory),
        closing(source.open()) as connector,
        local_connectors([connector]),
    ):
        assert local_relationships.discover("shop", frozenset()) == 0
        # The duplicate also makes places.key a potential new child.
        rows = {item["child_id"]: item for item in reviews.list_reviews("shop")}
        assert rows["orders"]["version"] == saved["version"]
        assert _edges() == ["people"]
