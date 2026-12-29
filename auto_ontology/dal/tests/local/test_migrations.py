# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Both the previous and latest SQLite revisions are real immutable migrations."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from auto_ontology.dal import application, local_migrations, schema, session
from auto_ontology.dal.datasources import fetch_composite_foreign_keys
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


def test_existing_definitions_start_without_a_review_reason(tmp_path: Path) -> None:
    with session.local_store(tmp_path / "db") as engine:
        local_migrations.upgrade(engine, "local_012_named_fks")
        write = session.store().query_write
        write(schema.term.insert().values(name="Order", description="kept"))
        write(
            schema.column_attribute.insert().values(
                name="Key",
                term_name="Order",
                source_column="id",
                table_id="orders",
                description="kept",
            )
        )
        local_migrations.upgrade(engine)
        for table in (schema.term, schema.column_attribute):
            assert session.store().query_read(
                select(
                    table.c.description, table.c.review_reason, table.c.repair_reason
                )
            ) == [{"description": "kept", "review_reason": None, "repair_reason": None}]


def test_upgrade_preserves_open_reviews_and_independent_audit(tmp_path: Path) -> None:
    with session.local_store(tmp_path / "db") as engine:
        local_migrations.upgrade(engine, "local_013_review_reasons")
        write = session.store().query_write
        write(schema.term.insert().values(id="t", name="Order", review_reason="scope"))
        local_migrations.upgrade(engine)
        assert session.store().query_read(
            select(schema.term.c.review_reason, schema.term.c.repair_reason)
        ) == [{"review_reason": "scope", "repair_reason": None}]
        events = schema.definition_review_event
        write(
            events.insert().values(
                table_id="orders",
                item_id="t",
                kind="term",
                stage="guard",
                reason="insufficient",
                claim="scope",
                outcome="flagged",
                recheck="unverified",
            )
        )
        write(schema.term.delete())
        (event,) = session.store().query_read(select(events))
        assert event["item_id"] == "t" and event["id"] and event["recorded_at"].tzinfo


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


def test_slack_upgrade_keeps_existing_memory_and_upload_owners(tmp_path: Path) -> None:
    with session.local_store(tmp_path / "db") as engine:
        local_migrations.upgrade(engine, "local_014_repair_reasons")
        db = session.store()
        db.query_write(schema.catalog_database.insert().values(id="db", name="music"))
        upload = schema.conversation_upload
        for origin in ("upload", "app"):
            db.query_write(
                upload.insert().values(
                    database_id="db",
                    conversation_id=origin,
                    file_name="same.json",
                    uploaded_by=f"owner-{origin}",
                    status="ready",
                    size_bytes=50,
                    turns=3,
                    origin=origin,
                    source_version=datetime(2026, 12, 20, tzinfo=UTC)
                    if origin == "app"
                    else None,
                )
            )
        query = select(upload).order_by(upload.c.id)
        before = db.query_read(query)
        local_migrations.upgrade(engine)
        assert db.query_read(query) == before
        db.query_write(
            upload.insert().values(
                database_id="db",
                conversation_id="slack:T1:C1",
                file_name="channel",
                size_bytes=0,
                status="ingesting",
                origin="slack",
            )
        )
        assert len(db.query_read(query)) == 3
        db.query_write(schema.catalog_database.delete())
        assert db.query_read(query) == []


@pytest.mark.parametrize("revision", ["local_010_concepts", "local_011_catalog"])
def test_upgrade_recovers_complete_foreign_keys_only(
    tmp_path: Path, revision: str
) -> None:
    with session.local_store(tmp_path / "db") as engine:
        local_migrations.upgrade(engine, revision)
        write = session.store().query_write
        write(schema.catalog_database.insert().values(id="db", name="warehouse"))
        write(
            schema.catalog_schema.insert().values(
                id="s", database_id="db", name="public"
            )
        )
        for table in ("child", "parent"):
            write(
                schema.catalog_table.insert().values(
                    id=table, name=table, schema_id="s"
                )
            )
            for i in range(1, 4):
                write(
                    schema.catalog_column.insert().values(
                        id=f"{table}{i}",
                        table_id=table,
                        name=f"c{i}",
                        ordinal_position=i,
                    )
                )
        for i in (1, 2):
            write(
                schema.column__foreign_key.insert().values(
                    source_column_id=f"child{i}", target_column_id=f"parent{i}"
                )
            )
        # One pair belongs to two keys. A third key lost its second edge.
        for name, columns in (("both", (1, 2)), ("single", (1,)), ("broken", (2, 3))):
            for position, i in enumerate(columns, 1):
                write(
                    schema.catalog_key_member.insert().values(
                        table_id="child",
                        kind="foreign",
                        constraint_name=name,
                        ordinal_position=position,
                        column_id=f"child{i}",
                        target_column_id=f"parent{i}",
                    )
                )
        member = schema.column__foreign_key_constraint
        if revision == "local_011_catalog":
            # A store already partially populated by ingestion.
            write(
                member.insert().values(
                    source_column_id="child1",
                    target_column_id="parent1",
                    constraint_name="single",
                )
            )

        local_migrations.upgrade(engine)

        assert {
            (row["source_column_id"], row["constraint_name"])
            for row in session.store().query_read(select(member))
        } == {("child1", "both"), ("child2", "both"), ("child1", "single")}
        (key,) = fetch_composite_foreign_keys(["child"])
        assert [
            (p["source_column"], p["target_column"], p["shared"]) for p in key["pairs"]
        ] == [
            ("c1", "c1", True),
            ("c2", "c2", False),
        ]
