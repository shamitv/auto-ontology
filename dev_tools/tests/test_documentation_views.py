# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""SQL semantics take priority over view labels in dictionary evidence."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import provider, evidence, pipeline, views


def observe(path: Path, sql: str, hide: str = "") -> dict:
    with closing(sqlite3.connect(path)) as db:
        db.executescript(sql)
        tables = []
        for name, kind in db.execute(
            "SELECT name,type FROM sqlite_schema WHERE type IN ('view','table') ORDER BY name"
        ):
            if name == hide:
                continue
            rows = db.execute(
                "SELECT name,pk FROM pragma_table_info(?)", (name,)
            ).fetchall()
            tables.append(
                dict(
                    id="id." + name,
                    name=name,
                    schema_name="main",
                    table_type=kind,
                    pk=[c for c, pk in rows if pk],
                    columns=[
                        dict(id=f"{name}.{i}", name=c) for i, (c, _) in enumerate(rows)
                    ],
                )
            )
    scope = provider.Scope.from_catalog(
        dict(database_name=path.stem, fingerprint="test", tables=tables, links=[])
    )
    with closing(SQLiteDatabase(str(path), read_only=True)) as connection:
        result = evidence.for_scope(
            provider.SQLiteProvider(connection), scope, include_examples=True
        )
        assert not connection._conn.in_transaction
    return {
        record["evidence"]["T"]["table"]: record["evidence"]
        for record in result.values()
    }


_SCHEMA = """
CREATE TABLE vendor (code int primary key, label text);
CREATE TABLE request ("ref" int primary key, vendor_code int, fee real, adjustment real, sent text);
CREATE VIEW "Annual trend" AS
  SELECT DISTINCT v.* FROM vendor v JOIN request r ON r.vendor_code=v.code
  WHERE r.sent BETWEEN DATETIME('first-private-literal') AND DATETIME('second-private-literal');
CREATE VIEW "Detail rows" AS SELECT v.label, r.*, (r.fee * (1-r.adjustment)) AS adjusted
  FROM vendor v INNER JOIN request r ON v.code=r.vendor_code;
CREATE VIEW "Outcomes" AS SELECT label,SUM(adjusted) AS total FROM "Detail rows" GROUP BY label;
CREATE VIEW "Self" AS SELECT v.label FROM vendor v WHERE v.code>(select avg(code) from vendor);
CREATE VIEW "Rollup"(renamed) AS WITH filtered AS (select code from vendor)
SELECT MAX(filtered.code) FROM filtered;
CREATE VIEW "Join" AS SELECT v.label,r.ref FROM vendor v LEFT JOIN request r ON r.vendor_code=v.code;
CREATE VIEW "Rank" AS SELECT ref, SUM(fee) OVER (PARTITION BY vendor_code ORDER BY ref) AS running FROM request;
"""


def test_lineage_and_grain(tmp_path: Path) -> None:
    result = observe(tmp_path / "s.db", _SCHEMA)
    year = result["Annual trend"]
    assert year["T"]["view"]["grain"] == "distinct"
    assert year["T"]["view"]["grouping"] == []
    assert "request.sent" in year["T"]["view"]["filters"][0]
    assert "private-literal" not in json.dumps(result)
    assert year["C1"]["lineage"]["inputs"][0]["column_id"] == "vendor.1"
    detail = result["Detail rows"]
    assert "from request joined with vendor" in detail["T"]["view"]["row"]
    assert detail["C6"]["lineage"]["scales"][0]["unit"] == "fraction"
    assert (
        detail["C6"]["lineage"]["expression"]
        == "(request.fee × (1 − request.adjustment))"
    )
    outcomes = result["Outcomes"]
    assert outcomes["T"]["view"]["grain"] == "group"
    assert [c["column"] for c in outcomes["C1"]["lineage"]["inputs"]] == ["adjusted"]
    assert {c["column"] for c in outcomes["C1"]["lineage"]["origins"]} == {
        "fee",
        "adjustment",
    }
    assert outcomes["C1"]["lineage"]["operation"] == "sum"
    assert "AVG(vendor.code)" in result["Self"]["T"]["view"]["row"]
    assert result["Rollup"]["T"]["view"]["grain"] == "aggregate"
    assert result["Rollup"]["C0"]["lineage"]["inputs"][0]["column_id"] == "vendor.0"
    assert "left join" in result["Join"]["T"]["view"]["joins"][0]
    assert result["Join"]["T"]["view"]["warnings"]
    assert result["Rank"]["T"]["view"]["grain"] == "window"
    window = result["Rank"]["C1"]["lineage"]
    assert window["operation"] == "window"
    assert [c["column"] for c in window["inputs"]] == ["fee"]
    assert [c["column"] for c in window["partition"]] == ["vendor_code"]
    assert [c["column"] for c in window["ordering"]] == ["ref"]


@pytest.mark.parametrize(
    ("op", "grain"), [("UNION", "union"), ("UNION ALL", "union all")]
)
def test_set_operations_and_quoted_names(tmp_path: Path, op: str, grain: str) -> None:
    data = observe(
        tmp_path / "u.db",
        f"""
      CREATE TABLE "a.b"("odd""value" TEXT);
      CREATE TABLE b(value);
      CREATE VIEW mix AS SELECT "odd""value" AS label FROM "a.b" {op}
          SELECT value FROM b ORDER BY label;
    """,
    )["mix"]
    assert data["T"]["view"]["grain"] == grain
    assert data["T"]["view"]["ordering"] == ["label ascending"]
    assert [r["column"] for r in data["C0"]["lineage"]["inputs"]] == [
        'odd"value',
        "value",
    ]


def test_qualification_with_explicit_catalog_across_sqlglot_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = views.qualify

    # SQLGlot 30.41 removed infer_schema. Simulate the shared keyword set
    # even when running on a version that still accepts that argument.
    def qualify(query, *, dialect, schema, quote_identifiers, identify):
        return original(
            query,
            dialect=dialect,
            schema=schema,
            quote_identifiers=quote_identifiers,
            identify=identify,
        )

    monkeypatch.setattr(views, "qualify", qualify)
    data = observe(
        tmp_path / "scoped.db",
        """
        CREATE TABLE asset(code TEXT);
        CREATE TABLE restricted(code TEXT);
        CREATE VIEW listed AS SELECT * FROM asset;
        CREATE VIEW private_list AS SELECT * FROM restricted;
        """,
        hide="restricted",
    )
    assert data["listed"]["C0"]["lineage"]["inputs"][0]["column_id"] == "asset.0"
    assert data["private_list"]["T"]["view"]["status"] == "unresolved"


def test_hidden_dependencies_and_literals_never_enter_profile(tmp_path: Path) -> None:
    data = observe(
        tmp_path / "audit.db",
        """
        CREATE TABLE hidden(secret TEXT);
        INSERT INTO hidden VALUES ('private_value');
        CREATE VIEW misleading AS SELECT secret AS public FROM hidden;
        CREATE VIEW indirect AS SELECT * FROM misleading;
    """,
        hide="hidden",
    )
    for entry in data.values():
        assert (
            entry["T"]["coverage"] == "skipped"
            and entry["T"]["view"]["status"] == "unresolved"
        )
        assert entry["C0"]["lineage"]["inputs"] == []
    assert not any(s in json.dumps(data) for s in ("secret", "private_value", "hidden"))


def test_restricted_aliases_and_type_coercion(tmp_path: Path) -> None:
    data = observe(
        tmp_path / "typed.db",
        """
        CREATE TABLE actor(firstName TEXT,lastName TEXT);
        WITH RECURSIVE seq(n) AS (SELECT 0 UNION ALL SELECT n+1 FROM seq WHERE n<15)
        INSERT INTO actor SELECT 'redacted_'||n,'private' FROM seq;
        CREATE VIEW people AS SELECT firstName AS nickname, firstName+'hidden'+lastName AS person FROM actor;
    """,
    )["people"]
    assert data["C0"]["withheld"] == "restricted input"
    assert "zero" in data["C1"]["lineage"]["warnings"][0]
    assert all(
        s not in json.dumps(pipeline._summaries(data))
        for s in ("hidden", "private", "redacted")
    )


def test_cycles_and_unsupported_expressions_are_local_gaps() -> None:
    relations = {
        n: provider.Relation(n, "main", n, n, "view", {"value": n + "0"}, ())
        for n in ("a", "b", "c", "d")
    }
    definitions = {
        "a": "CREATE VIEW a AS SELECT value FROM b",
        "b": "CREATE VIEW b AS SELECT value FROM a",
        "c": "CREATE VIEW c AS SELECT mystery('hidden') AS value FROM a",
    }
    results = views.analyze(relations, definitions)
    assert set(results) == set(relations)
    for result in results.values():
        assert (
            result.facts["status"] == "unresolved"
            and result.field("value")["status"] == "unresolved"
        )


def test_sql_summary_review_keeps_lineage_on_abstention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace
    from unittest.mock import Mock
    from py_ontology.documentation import review

    data = observe(
        tmp_path / "cash.db",
        """
        CREATE TABLE income (sector text, amount real, region text);
        CREATE VIEW payments AS SELECT sector, SUM(amount) AS sum_value FROM income
        WHERE region='unshared' GROUP BY sector;
    """,
    )["payments"]
    packet = dict(slots=dict(T="", C0="sector", C1="sum_value"), evidence=data)
    model = Mock()
    model.invoke.return_value = SimpleNamespace(
        content='{"T":true,"C0":false,"C1":true}',
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
    )
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    author = review.Author()
    docs = review.describe(author, packet)
    assert (
        docs["T"]["status"] == "reviewed"
        and "group per income.sector" in docs["T"]["text"]
    )
    assert docs["C0"]["status"] == "unresolved" and "C0" in docs["C0"]["refs"]
    assert "SUM(income.amount)" in docs["C1"]["text"]
    assert not any(
        token in str(model.invoke.call_args)
        for token in ("unshared", "SELECT sector", "column_id")
    )
    assert author.usage["reviews"] == 1 and author.usage["view_input_tokens"] == 100
    exhausted = review.Author(tokens_left=10)
    gaps = review.describe(exhausted, packet)
    assert exhausted.usage["budget_gaps"] == 3
    assert all(
        s in item["refs"] and item["status"] == "unresolved" for s, item in gaps.items()
    )
    model.invoke.assert_called_once()
