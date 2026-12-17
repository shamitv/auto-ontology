# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Both the previous and latest SQLite revisions are real immutable migrations."""

from pathlib import Path

from sqlalchemy import inspect, select

from auto_ontology.dal import application, local_migrations, schema, session
from auto_ontology.dal.local_schema import CATALOG
from auto_ontology.vdb.schema import VECTORS


def test_upgrade_from_catalog(tmp_path: Path) -> None:
    with session.local_store(tmp_path / "db") as engine:
        local_migrations.upgrade(engine, "local_001_catalog")
        record = session.store().query_write(
            schema.term.insert().values(name="original").returning(schema.term.c.id)
        )
        local_migrations.upgrade(engine)
        assert session.store().query_read(select(schema.term.c.id)) == record
        assert (
            session.store().query_read("PRAGMA application_id")[0]["application_id"]
            == local_migrations.APPLICATION_ID
        )
        inspector = inspect(engine)
        for tables in (CATALOG, application.APPLICATION, VECTORS):
            for name, table in tables.tables.items():
                assert {col["name"] for col in inspector.get_columns(name)} == set(
                    table.c.keys()
                )
        assert session.store().query_read(
            "SELECT version_num FROM alembic_version"
        ) == [{"version_num": local_migrations.head()}]
