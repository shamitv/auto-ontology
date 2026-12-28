# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Reproduce the same two source catalogs without a running database server."""

import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pandas as pd
import pytest
from sqlalchemy import Engine, select


def test_fixture_sources(chinook: Path, pagila: dict[str, Any]) -> None:
    with sqlite3.connect(chinook) as db:
        assert db.execute("SELECT count(*) FROM Track").fetchone() == (3503,)
    assert pagila["database_name"] == "pagila"
    assert set(pagila["tables"].table_schema) == {"public", "analytics"}
    assert len(pagila["columns"]) == 145
    assert len(pagila["fks"]) == 39


def test_postgres_schema_picker_and_profiler_use_the_same_name(
    local: Engine, pagila: dict[str, Any]
) -> None:
    from auto_ontology.catalog.store.schemas import _table_ids_by_name
    from auto_ontology.catalog.write import populate_tabular_data
    from auto_ontology.connectors import registry
    from auto_ontology.dal import schema
    from auto_ontology.ingestion_service import profiling
    from py_ontology import _runtime, _sources

    # Two legal identifiers differ only by whitespace. Keep both in the
    # catalog to check that narrowing the scope also withholds old profiles.
    for frame in pagila.values():
        if isinstance(frame, pd.DataFrame):
            frame.replace("analytics", " public ", inplace=True)
    populate_tabular_data(pagila, num_workers=1, dialect="postgres")
    ids = _table_ids_by_name("pagila")
    with local.connect() as db:
        database_id = db.scalar(select(schema.catalog_database.c.id))
    row = _sources.candidate(
        dict(
            type="postgres",
            database="pagila",
            host="db.invalid",
            user="u",
            password="p",
            schemas=[" public "],
        ),
        {},
    )
    driver = Mock(database_name="pagila")
    with patch.object(registry, "create_connector", return_value=driver) as connect:
        driver.get_schemas.return_value = ["public"]
        with pytest.raises(ValueError):
            _sources.test_source(row)
        driver.get_schemas.return_value = ["public", " public "]
        assert _sources.test_source(row) == ["public", " public "]
        saved = _sources.Source.saved(row)
        saved.open().close()
        assert connect.call_args.args[1] == [" public "]
    startup = _sources.Source.startup(saved.url + "?schemas=%20public%20")
    for source in (saved, startup):
        with patch.object(_runtime, "source_for", return_value=source):
            allowed = profiling._scope(
                database_id, ids[" public ", "category_rollup"], 2
            )
            assert allowed.schema == " public "
            with pytest.raises(profiling._Skip, match="excluded_schema"):
                profiling._scope(database_id, ids["public", "film"], 2)
