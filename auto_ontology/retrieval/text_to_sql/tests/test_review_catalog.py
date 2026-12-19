# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Ground generated and reviewed SQL with evidence independent of column labels."""

from typing import Any

import pytest

from auto_ontology.retrieval.text_to_sql.react import review_catalog as rc
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext
from auto_ontology.retrieval.text_to_sql.tests.react_fakes import SQLiteConnector


def test_profiles_use_whole_table_without_sending_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = SQLiteConnector("""CREATE TABLE "a""b" (v, n, fee, id);
        INSERT INTO "a""b" VALUES (1,1,1.25,20), (1,2,3.25,21), (1,2,0.25,22);""")
    cols = [dict(name=n, data_type="REAL") for n in ("v", "n", "fee", "id")]
    facts = rc._profiles(db, 'a"b', cols)
    assert "one on every row" in facts["v"]
    assert "2 distinct" in facts["n"]
    assert "fractional values" in facts["fee"]
    assert "unique per row" in facts["id"]
    assert "3.25" not in str(facts)
    monkeypatch.setattr(rc, "_MAX_ROWS", 2)
    assert not rc._profiles(db, 'a"b', cols)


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
    assert all(s not in info.render() for s in ("guessed quantity", "hidden", "wrong"))
    assert not db.executed
