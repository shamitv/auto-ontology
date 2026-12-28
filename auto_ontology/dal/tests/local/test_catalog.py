# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Source dialect and file are independent of the instance database."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest.mock import patch

from sqlalchemy import Engine, select

from auto_ontology.catalog.write import populate_tabular_data
from auto_ontology.dal import schema as s, session


def test_pagila_catalog(local: Engine, pagila: dict[str, Any]) -> None:
    for _ in range(2):
        populate_tabular_data(pagila, num_workers=2, dialect="postgres")
        with local.connect() as db:
            assert len(db.scalars(select(s.catalog_table.c.id)).all()) == 26
            assert db.scalar(
                select(s.catalog_table.c.pk).where(
                    s.catalog_table.c.name == "film_actor"
                )
            ) == ["actor_id", "film_id"]
    assert not session.store().query_read("PRAGMA foreign_key_check")


def test_chinook_catalog(local: Engine, chinook: Path) -> None:
    from auto_ontology.connectors.registry import create_connector
    from auto_ontology.catalog.extract import extract_tabular_db_data

    source = create_connector(f"sqlite:///{chinook}")
    try:
        data = extract_tabular_db_data(source)
        populate_tabular_data(data, num_workers=2, dialect=source.dialect)
    finally:
        source.close()
    assert len(session.store().query_read("SELECT id FROM catalog_table")) == 11


def test_only_profiled_samples_can_be_reported_as_complete(
    local: Engine, tmp_path: Path
) -> None:
    from auto_ontology.catalog.ingest import ingest_catalog
    from auto_ontology.catalog.store.schemas import _table_ids_by_name
    from auto_ontology.connectors.sqlite import SQLiteDatabase
    from auto_ontology.dal import datasources
    from auto_ontology.retrieval.text_to_sql.react.catalog import _column_line
    from auto_ontology.semantic.description_values import apply_description_values
    from auto_ontology.semantic.models import DescriptionValues
    from auto_ontology.semantic.visit_enter import calculate_columns_profiling
    from auto_ontology.server.datasources import service

    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE orders (status TEXT, tier TEXT, region TEXT, label TEXT, token TEXT);
            INSERT INTO orders VALUES
                ('Open', 'A', 'West', 'x', 'ok'),
                ('Shipped', 'B', 'East', 'y', 'a' || char(0) || 'b');
        """)
    with closing(SQLiteDatabase(str(path), read_only=True)) as source:
        ingest_catalog(source)
        tid = _table_ids_by_name("shop")["main", "orders"]
        table = datasources.fetch_table_by_id(tid)
        assert table

        def profile() -> None:
            calculate_columns_profiling(
                table, datasources.fetch_table_context(tid)["columns"], source
            )

        def read() -> dict[str, dict[str, Any]]:
            columns = datasources.fetch_tables_by_ids([tid])[0]["columns"]
            return {col["name"]: col for col in columns}

        profile()
        cols = read()
        assert "all when profiled" in _column_line(cols["status"], {})
        assert cols["token"]["sample_values"] == ["ok"]
        assert cols["token"]["sample_values_complete"] is False
        with (
            patch.object(service, "_refresh_vdb_embeddings"),
            patch.object(service, "_refresh_semantic_column_attribute_embeddings"),
        ):
            service.update_node_properties(
                cols["status"]["id"], {"sample_values": ["Open"]}
            )
        apply_description_values(
            table,
            list(cols.values()),
            [DescriptionValues(column_name="tier", values=["A"])],
            set(),
        )
        assert cols["tier"]["sample_values_complete"] is None
        datasources.apply_metadata_batch(
            "shop",
            [],
            [
                dict(
                    table_name="orders", column_name="region", sample_values='["East"]'
                ),
                dict(
                    table_name="orders",
                    column_name="label",
                    description="Original label",
                ),
            ],
        )
        edited = read()
        for name, value in (("status", "Open"), ("tier", "A"), ("region", "East")):
            assert edited[name]["sample_values"] == [value]
            assert edited[name]["sample_values_complete"] is None
            assert "all when profiled" not in _column_line(edited[name], {})
        assert edited["label"]["sample_values_complete"] is True
        profile()
        refreshed = read()
        assert set(refreshed["status"]["sample_values"]) == {"Open", "Shipped"}
        assert refreshed["status"]["sample_values_complete"] is True
