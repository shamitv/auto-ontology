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
