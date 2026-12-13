# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Disposable PostgreSQL fixture for worker integration tests."""

from collections.abc import Iterator
from contextlib import closing
import os
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.infra.postgres import get_postgres_connection_string
from auto_ontology.ingestion_service import profiling as worker


@pytest.fixture
def source(monkeypatch: pytest.MonkeyPatch) -> Iterator[PostgresDatabase]:
    if not os.getenv("POSTGRES_USER"):
        pytest.skip("Requires PostgreSQL and a migrated test catalog")
    name = f"profile_{uuid4().hex[:12]}"
    admin = get_postgres_connection_string()
    url = admin.rsplit("/", 1)[0] + "/" + name
    monkeypatch.setenv("CONNECTION_STRINGS", url)
    monkeypatch.setattr(worker, "is_vault_configured", lambda: False)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            with psycopg.connect(url) as scratch:
                scratch.execute("""
                    CREATE TABLE parent (b int, a int, PRIMARY KEY (a,b));
                    CREATE TABLE child (
                        x int, y int, z int, amount numeric(12,3),
                        CONSTRAINT first_key FOREIGN KEY (x,y) REFERENCES parent (a,b),
                        CONSTRAINT second_key FOREIGN KEY (x,z) REFERENCES parent (a,b)
                    );
                    COMMENT ON COLUMN child.amount IS 'Amount in ledger currency';
                    CREATE TABLE "Quoted""Name" (id int);
                    CREATE VIEW excluded AS SELECT a FROM parent;
                    INSERT INTO parent VALUES (1,1);
                    INSERT INTO child VALUES (1,1,1,42);
                """)
            with closing(PostgresDatabase(url)) as db:
                ingest_catalog(db)
                yield db
        finally:
            conn.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )
            store().query_write(
                s.catalog_database.delete().where(s.catalog_database.c.name == name)
            )
