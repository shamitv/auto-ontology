# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the shared evidence flow without opening a source connection."""

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import evidence, pipeline, provider
from py_ontology.documentation._snapshot import Table


def relation(ident: str, schema: str) -> dict:
    return dict(
        id=ident,
        schema_name=schema,
        name='record."entry',
        table_type="base table",
        columns=[dict(id=ident + "c", name="key.column")],
        pk=["key.column"],
    )


def scope(*tables: dict) -> dict:
    return dict(
        database_name="source", fingerprint="revision", tables=list(tables), links=[]
    )


class Fake:
    capabilities = provider.Capabilities("other")

    def snapshot(self, source: provider.Scope, *, examples: bool) -> dict[str, Table]:
        return {
            ident: Table(
                dict(
                    slots={"T": "", "C0": "key.column"},
                    evidence={
                        "T": {"table": t.name, "coverage": "full", "rows": 1},
                        "C0": {"field": "key.column", "primary_key": True},
                    },
                ),
                columns={"key.column": [1]},
            )
            for ident, t in source.relations.items()
        }


def test_providers_share_bindings(tmp_path: Path) -> None:
    raw = scope(relation("a", "one"), relation("b", "two"))
    raw["links"] = [dict(child_id="ac", parent_id="bc")]
    target = provider.Scope.from_catalog(raw)
    packets = evidence.for_scope(Fake(), target, include_examples=False)
    assert packets.keys() == {"a", "b"}
    assert target.relations["a"].reference("key.column")["column_id"] == "ac"
    link = packets["a"]["evidence"]["L0"]
    assert link["child"] != link["parent"] and link["matched_child_rows"] == 1
    raw["links"][0]["parent_id"] = "outside"
    with pytest.raises(ValueError, match="outside"):
        provider.Scope.from_catalog(raw)
    db = tmp_path / "source.sqlite"
    with closing(sqlite3.connect(db)) as c:
        c.executescript(
            'CREATE TABLE "record.""entry" ("key.column" INTEGER PRIMARY KEY); INSERT INTO "record.""entry" VALUES (1);'
        )
    with closing(SQLiteDatabase(str(db), read_only=True)) as source:
        real = provider.resolve(source)
        assert real
        single = provider.Scope.from_catalog(scope(relation("a", "main")))
        data = evidence.for_scope(real, single, include_examples=False)
        assert (
            data["a"]["evidence"]["T"]
            == evidence.for_scope(Fake(), single, include_examples=False)["a"][
                "evidence"
            ]["T"]
        )
        assert not source._conn.in_transaction
        with pytest.raises(ValueError, match="scope"):
            real.snapshot(target, examples=False)
    assert provider.resolve(object()) is None


def test_absent_capabilities_and_recursive_filter() -> None:
    target = relation("v", "main")
    target["table_type"] = "view"
    raw = provider.Scope.from_catalog(scope(target))
    data = evidence.for_scope(Fake(), raw, include_examples=False)
    assert "view definition unavailable" in data["v"]["evidence"]["T"]["omissions"]
    assert pipeline._summaries(
        {
            "T": {
                "source": [
                    {
                        "counts": ["private"],
                        "rows": 4,
                        "linked_examples_for_x": ["private"],
                    }
                ]
            }
        }
    ) == {"T": {"source": [{"rows": 4}]}}
