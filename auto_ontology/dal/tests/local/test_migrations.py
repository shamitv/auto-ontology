# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Both the previous and latest SQLite revisions are real immutable migrations."""

from pathlib import Path

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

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


def test_catalog_upgrade_preserves_uploaded_files(tmp_path: Path) -> None:
    with session.local_store(tmp_path / "db") as engine:
        local_migrations.upgrade(engine, "local_010_concepts")
        write = session.store().query_write
        write(schema.catalog_database.insert().values(id="db", name="original"))
        upload = schema.conversation_upload
        write(
            upload.insert().values(
                id="original",
                database_id="db",
                conversation_id="chat",
                file_name="chat.json",
                size_bytes=500,
                status="ready",
                uploaded_by="owner",
            )
        )
        local_migrations.upgrade(engine)
        assert session.store().query_read(
            select(
                upload.c.id,
                upload.c.uploaded_by,
                upload.c.status,
                upload.c.origin,
                upload.c.source_version,
            )
        ) == [
            {
                "id": "original",
                "uploaded_by": "owner",
                "status": "ready",
                "origin": "upload",
                "source_version": None,
            }
        ]
        with pytest.raises(IntegrityError, match="ck_conversation_upload_origin_value"):
            write(upload.update().values(origin="unknown"))
