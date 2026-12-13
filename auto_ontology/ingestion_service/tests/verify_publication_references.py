# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Run pytest explicitly on this file with a migrated scratch catalog.

Set PROFILE_TEST_SQLTERRAIN_DSN and PROFILE_TEST_PAIRED_DSN to read-only
PostgreSQL copies of the two small warehouses. Set PROFILE_TEST_SQLTERRAIN_SQLITE
and PROFILE_TEST_PAIRED_SQLITE to the corresponding SQLite files. Only the
test reads SQLite, after discovery, approval, publication and fresh chat.
"""

from contextlib import closing
from decimal import Decimal
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

import pytest

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service.discovery import publication
from .test_publication import QUESTION, _refusal, _stage, ask, reviewed
from .verify_discovery_references import _independent_errors, shipment_experiment
from .verify_profiling_references import _reference


def _check_answer(path: str, answer: dict[str, Any]) -> str:
    """Choose the reading on closed controls and compute the open line separately."""
    errors = _independent_errors(path)
    (method,) = [name for name, count in errors.items() if count == 0]
    assert max(errors.values()) > 0
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        updates = conn.execute("""
            SELECT u.order_id, u.order_line_no, substr(u.reported_at, 1, 7), u.reported_qty
            FROM supplier_shipment_update u
            JOIN purchase_order_line l
              ON u.order_id = l.order_id AND u.order_line_no = l.line_no
            WHERE l.line_status = 'open' ORDER BY u.update_no
        """).fetchall()
    ((order_id, line, month),) = {row[:3] for row in updates}
    quantities = [Decimal(str(row[3])) for row in updates]
    if method == "sum":
        expected, expression, description = sum(quantities), "sum(v)", "sum of updates"
    else:
        expected = quantities[-1]
        expression, description = "array_agg(v ORDER BY seq DESC)", "latest update"
    sql = answer["sql_code"]
    assert expression in sql and "='open'" in sql and f"{month}-01" in sql
    (row,) = json.loads(answer["sql_response_from_db"][0])
    assert (row["k0"], row["k1"]) == (order_id, line)
    assert Decimal(row["quantity"]) == expected
    text = answer["response"]
    assert f"{row['quantity']} each" in text and description in text
    assert f"{month} UTC" in text
    return method


def test_paired_publications(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_GOVERNED_RULES", "true")
    outcomes = set()
    for prefix in ("PROFILE_TEST_SQLTERRAIN", "PROFILE_TEST_PAIRED"):
        if not os.getenv(prefix + "_DSN") or not os.getenv(prefix + "_SQLITE"):
            pytest.skip("Both PostgreSQL and SQLite warehouse pairs are required")
        with _reference(prefix + "_DSN", monkeypatch) as db:
            fixture, experiment = shipment_experiment(db)
            fixture.discover(experiment)
            definition = reviewed(fixture, "supplier_shipment_update")
            try:
                ident = _stage(definition)
                proof = publication.verify_publication(ident, actor="manager")
                assert (
                    proof["status"] == "staged" and proof["receipt"]["negative_refused"]
                )
                _refusal(db)
                publication.activate_publication(ident, actor="manager")
                active = publication.read_publication(ident)
                assert active["status"] == "verified"
                assert active["definition_hash"] == definition["definition_hash"]
                answer = ask(db)
                assert definition["definition_hash"] in answer["response"]
                outcomes.add(_check_answer(os.environ[prefix + "_SQLITE"], answer))
                _refusal(db, QUESTION + " in 1900-02 UTC")
                publication.withdraw_publication(ident, actor="manager")
                _refusal(db)
            finally:
                store().query_write(
                    s.term.delete().where(s.term.c.id == definition["term_id"])
                )
    assert outcomes == {"sum", "latest"}
