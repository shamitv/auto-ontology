# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local storage tests must work with all PostgreSQL access disabled."""

import json
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
import pytest

from dev_tools.fixtures.build_sqlite_fixtures import SQL_DIR


@pytest.fixture(autouse=True)
def no_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("PostgreSQL connection attempted by the local application")

    monkeypatch.setattr(psycopg, "connect", unexpected)
    monkeypatch.setattr(psycopg.Connection, "connect", unexpected)


@pytest.fixture
def chinook(tmp_path: Path) -> Path:
    path = tmp_path / "chinook.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript((SQL_DIR / "chinook.sql").read_text(encoding="utf-8-sig"))
    return path


@pytest.fixture
def pagila() -> dict[str, Any]:
    # Captured extract_tabular_db_data from the repository's seeded Pagila
    # source. Exclude volatile query history, just replay its schema frames.
    data = json.loads(Path(__file__).with_name("pagila.json").read_text())
    return {k: pd.DataFrame(**v) if isinstance(v, dict) else v for k, v in data.items()}


@pytest.fixture
def local(tmp_path: Path):
    from py_ontology._storage import open_storage

    with open_storage(tmp_path) as engine:
        yield engine


@pytest.fixture
def semantic_catalog(local, pagila, chinook, monkeypatch):
    from auto_ontology.catalog.write import populate_tabular_data
    from auto_ontology.catalog.ingest import ingest_catalog
    from auto_ontology.connectors.registry import create_connector
    from dev_tools.fixtures import seed_graph_fixture as fixture

    monkeypatch.setattr(fixture, "_CATALOG_INDEX", None)
    populate_tabular_data(pagila, num_workers=2, dialect="postgres")
    source = create_connector(f"sqlite:///{chinook}")
    try:
        ingest_catalog(source)
    finally:
        source.close()
    terms = fixture.seed_terms()
    fixture.seed_semantic_fks(fixture.seed_column_attributes())
    return terms


@pytest.fixture
def full_catalog(semantic_catalog, monkeypatch):
    from dev_tools.fixtures import seed_graph_fixture as fixture
    from auto_ontology.server.custom_analyses import service as ca
    from auto_ontology.server.sql_attributes import service as sa

    for target, name in (
        (ca, "_embed_analysis"),
        (sa, "get_semantic_vdb"),
        (sa, "get_embed_params"),
        (sa, "_embed_sql_attribute"),
        (sa, "_reembed_sql_attribute"),
    ):
        monkeypatch.setattr(target, name, lambda *a, **kw: None)
    fixture.seed_sql_attributes(semantic_catalog)
    fixture.seed_custom_analyses()
    fixture.seed_pql_analyses()
    fixture.seed_zones()
    return semantic_catalog
