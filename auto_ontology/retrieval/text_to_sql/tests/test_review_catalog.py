# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Ground generated and reviewed SQL with evidence independent of column labels."""

from typing import Any

import pytest

from auto_ontology.retrieval.text_to_sql.react import review_catalog as rc
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext
from auto_ontology.retrieval.text_to_sql.react.sql_review import Review
from auto_ontology.retrieval.text_to_sql.tests.react_fakes import SQLiteConnector


def test_profiles_use_whole_table_without_sending_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = SQLiteConnector("""CREATE TABLE "a""b" (v, n, fee, id);
        INSERT INTO "a""b" VALUES (1,1,1.25,20), (1,2,3.25,21), (1,2,0.25,22);""")
    cols = [dict(name=n, data_type="REAL") for n in ("v", "n", "fee", "id")]
    facts = rc._profiles(db, 'a"b', cols).descriptions
    assert "one on every row" in facts["v"]
    assert "2 distinct" in facts["n"]
    assert "fractional values" in facts["fee"]
    assert "unique per row" in facts["id"]
    assert "3.25" not in str(facts)
    monkeypatch.setattr(rc, "_MAX_ROWS", 2)
    assert not rc._profiles(db, 'a"b', cols).descriptions


@pytest.mark.parametrize(
    "issue",
    [
        "none",
        "duplicate",
        "missing",
        "null",
        "mismatch",
        "cutoff",
        "unique",
        "constant",
    ],
)
def test_parent_matches_require_complete_nonnull_one_to_one_matches(monkeypatch, issue):
    setup = {
        "none": "",
        "duplicate": "INSERT INTO p VALUES (1, 4.25);",
        "missing": "DELETE FROM p WHERE k=2;",
        "null": "UPDATE p SET m=NULL WHERE k=2;",
        "mismatch": "UPDATE p SET m=42 WHERE k=2;",
        "cutoff": "INSERT INTO p VALUES (3, 5.5), (4, 6.5);",
        "unique": "DELETE FROM d WHERE rowid=3;",
        "constant": "UPDATE p SET m=1; UPDATE d SET v=1;",
    }
    db = SQLiteConnector(
        """
        CREATE TABLE p(k, m);
        INSERT INTO p VALUES (1, 4.25), (2, 9.5);
        CREATE TABLE d(x, v);
        INSERT INTO d VALUES (1, 4.25), (2, 9.5), (1, 4.25);
    """
        + setup[issue]
    )
    monkeypatch.setattr(rc, "_MAX_ROWS", 3)
    facts = rc._profiles(
        db, "d", [dict(name="v", data_type="REAL")], [("x", "p", "k", ["m"])]
    )
    assert facts.copied_from == ({"v": "p.m"} if issue == "none" else {})
    assert "4.25" not in str(facts)
    assert len(db.executed) == 1


def test_association_keys_override_generated_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = SQLiteConnector("CREATE TABLE flags (x, y)")
    ctx = ToolContext(connectors=[db])
    ctx.show_table("main", "circles")

    def edge(source: str, target: str) -> dict[str, Any]:
        return dict(
            use_in_join_paths=True,
            source_table_id="flags",
            source_table_name="flags",
            source_schema_name="main",
            source_column_name=source,
            source_column_id=source,
            target_column_name="k",
            target_schema_name="main",
            target_table_name=target,
            target_table_id=target,
            target_attribute_id=target,
        )

    def table(name: str) -> dict[str, Any]:
        return dict(
            name=name,
            database_name="shop",
            schema_name="main",
            columns=[
                dict(name=c, description="guessed quantity")
                for c in (["x", "y"] if name == "flags" else ["k"])
            ],
        )

    edges = [
        edge("x", "circles"),
        edge("y", "members"),
        edge("y", "hidden"),
        edge("x", "wrong"),
    ]
    monkeypatch.setattr(rc.local_relationships, "enabled", lambda n: n == "shop")
    monkeypatch.setattr(rc.attributes, "fetch_semantic_fk_join_groups", lambda n: edges)
    monkeypatch.setattr(
        rc.relationship_reviews,
        "list_reviews",
        lambda n: [
            dict(
                child_id="x",
                candidates=[
                    dict(attribute_id="wrong", status="rejected"),
                    dict(
                        attribute_id="circles",
                        status="approved",
                        non_null=17,
                        distinct_values=4,
                    ),
                ],
            )
        ],
    )
    monkeypatch.setattr(
        rc.datasources, "fetch_tables_by_ids", lambda ids: [table(n) for n in ids]
    )
    db.table_filter = type("Filter", (), {"keep": lambda self, n: n != "hidden"})()
    info = rc.neighborhood(ctx, db)
    assert "association" in info.render()
    assert "reference -> members.k" in info.render()
    assert "17 non-null, 4 distinct" in info.render()
    assert ("flags", "x") in info.repeating
    assert info.references == {
        ("flags", "x"): ("circles", "k"),
        ("flags", "y"): ("members", "k"),
    }
    assert all(s not in info.render() for s in ("guessed quantity", "hidden", "wrong"))
    assert not db.executed
    assert not rc.neighborhood(ctx, db, seeds=["hidden", "wrong"]).tables


@pytest.fixture
def catalog(monkeypatch: pytest.MonkeyPatch) -> tuple[ToolContext, SQLiteConnector]:
    db = SQLiteConnector("""
        CREATE TABLE Items (A INTEGER, B INTEGER, N INTEGER);
        INSERT INTO Items VALUES (1, 2, 1), (3, 4, 1);
    """)
    ctx = ToolContext(connectors=[db])
    ctx.show_table("main", "Unrelated")
    ctx.show_table("main", "Items")
    edges = [
        dict(
            use_in_join_paths=True,
            source_table_id=child,
            source_table_name=child,
            source_schema_name="main",
            source_column_name=column,
            source_column_id=child + column,
            target_column_name="Id",
            target_schema_name="main",
            target_table_name=parent,
            target_table_id=parent,
            target_attribute_id=parent,
        )
        for child, column, parent in [
            ("Items", "A", "Orders"),
            ("Items", "B", "Products"),
            ("Unrelated", "A", "Elsewhere"),
        ]
    ]

    def fetch(ids: list[str]) -> list[dict[str, Any]]:
        return [
            dict(
                name=name,
                database_name=db.database_name,
                schema_name="main",
                columns=[
                    dict(name=c, data_type="INTEGER")
                    for c in (["A", "B", "N"] if name == "Items" else ["Id", "A"])
                ],
            )
            for name in ids
        ]

    monkeypatch.setattr(rc.local_relationships, "enabled", lambda _: True)
    monkeypatch.setattr(rc.attributes, "fetch_semantic_fk_join_groups", lambda _: edges)
    monkeypatch.setattr(rc.relationship_reviews, "list_reviews", lambda _: [])
    monkeypatch.setattr(rc.datasources, "fetch_tables_by_ids", fetch)
    return ctx, db


def test_explicit_seeds_only_grow_their_component_in_input_order(catalog, monkeypatch):
    ctx, db = catalog
    assert not rc.neighborhood(ctx, db, seeds=[]).tables
    assert not rc.neighborhood(ctx, db, seeds=["missing"]).tables
    info = rc.neighborhood(ctx, db, seeds=["PRODUCTS", "items", "Products"])
    assert info.identifiers["Items"] == 'main."Items" ("A", "B", "N")'
    assert "one on every row" in info.measures["items", "n"]
    assert info.uniform_ones == {("items", "n")}
    assert list(info.tables) == ["Products", "Items", "Orders"]
    assert info.references == {
        ("items", "a"): ("orders", "id"),
        ("items", "b"): ("products", "id"),
    }
    assert not info.repeating
    monkeypatch.setattr(rc, "_MAX_TABLES", 2)
    limited = rc.neighborhood(ctx, db, seeds=["products", "items"])
    assert list(limited.tables) == ["Products", "Items"]
    assert limited.references == {("items", "b"): ("products", "id")}


def test_profile_budget_is_shared_across_retrievals_and_databases(catalog):
    ctx, db = catalog
    profiles: rc.ProfileCache = {}
    for database in ("one", "two", "three", "four"):
        db.database_name = database
        for table in ("items", "orders"):
            info = rc.neighborhood(ctx, db, seeds=[table], profile_cache=profiles)
            assert ("one on every row" in info.render()) == (database != "four")
    assert list(profiles) == [("one", "Items"), ("two", "Items"), ("three", "Items")]
    assert len(db.executed) == 3


def test_copied_field_is_reviewer_only_and_requires_approval(catalog, monkeypatch):
    ctx, db = catalog
    db._conn.executescript("""
        CREATE TABLE Products (Id INTEGER, A INTEGER);
        INSERT INTO Products VALUES (2,1),(4,2);
        UPDATE Items SET N=2 WHERE B=4;
        INSERT INTO Items VALUES (1,2,1);
    """)
    before = rc.neighborhood(ctx, db)
    assert not before.copied_from
    monkeypatch.setattr(
        rc.relationship_reviews,
        "list_reviews",
        lambda _: [
            dict(
                child_id="ItemsB",
                candidates=[
                    dict(
                        status="approved",
                        attribute_id="Products",
                        non_null=3,
                        distinct_values=2,
                    )
                ],
            )
        ],
    )
    info = rc.neighborhood(ctx, db)
    assert not info.uniform_ones
    assert info.copied_from == {("items", "n"): "Products.A"}
    assert "Products.A" not in info.render()
    assert len(db.executed) == 2


def test_retrieval_refreshes_after_an_empty_or_unrelated_result(catalog):
    ctx, db = catalog
    review = Review(object())

    def retrieve(table):
        return review.retrieve(
            ctx, [dict(name=table, database_name=db.database_name, schema_name="main")]
        )

    assert not retrieve("missing")
    assert set(retrieve("Unrelated")) == {"Unrelated", "Elsewhere"}
    assert set(retrieve("Orders")) == {"Orders", "Products", "Items"}
    assert "one on every row" in retrieve("Items")["Items"]
    assert len(db.executed) == 1


@pytest.mark.parametrize("meter", ["cost_status", "can_run_queries"])
@pytest.mark.parametrize("on_connector", [True, False])
def test_metered_lookups_preserve_links_without_probes(catalog, meter, on_connector):
    ctx, db = catalog
    setattr(db if on_connector else ctx, meter, lambda: True)
    info = rc.neighborhood(ctx, db)
    assert info.references["items", "a"] == ("orders", "id")
    assert "one on every row" not in info.render()
    assert not db.executed
