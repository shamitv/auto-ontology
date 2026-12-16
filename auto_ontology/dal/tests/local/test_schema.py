# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Both physical schema targets share the application's table expressions."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from auto_ontology.dal import schema as s
from auto_ontology.dal.local_schema import CATALOG
from auto_ontology.dal.sqlite import local_engine


def test_shared_metadata(tmp_path: Path) -> None:
    engine = local_engine(tmp_path / "db")
    CATALOG.create_all(engine)
    with engine.begin() as db:
        for i, synonyms in enumerate((None, [], ["cart", "bus", "cart"])):
            record = (
                db.execute(
                    insert(s.term)
                    .values(name=str(i), synonyms=synonyms)
                    .returning(s.term)
                )
                .mappings()
                .one()
            )
            assert record["synonyms"] == synonyms
            assert UUID(record["id"])
            assert record["created"].tzinfo == UTC
        history = s.semantic_compilation_history
        db.execute(insert(history).values(started_at=datetime.now(UTC)))
        assert db.scalar(select(history.c.id)) == 1
        assert db.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    engine.dispose()
    pg = str(CreateTable(s.term).compile(dialect=postgresql.dialect()))
    assert "TEXT[]" in pg and "gen_random_uuid" in pg
