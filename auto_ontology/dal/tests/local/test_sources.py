# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Reproduce the same two source catalogs without a running database server."""

import sqlite3
from pathlib import Path
from typing import Any


def test_fixture_sources(chinook: Path, pagila: dict[str, Any]) -> None:
    with sqlite3.connect(chinook) as db:
        assert db.execute("SELECT count(*) FROM Track").fetchone() == (3503,)
    assert pagila["database_name"] == "pagila"
    assert set(pagila["tables"].table_schema) == {"public", "analytics"}
    assert len(pagila["columns"]) == 145
    assert len(pagila["fks"]) == 39
