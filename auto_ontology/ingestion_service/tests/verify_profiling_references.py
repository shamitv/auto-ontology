# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Run this file explicitly with pytest against read-only sources and a scratch catalog."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest
from sqlalchemy import select

from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.catalog.store.schemas import _column_ids_by_name, _table_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import config
from auto_ontology.ingestion_service.profiling import (
    execute_profile,
    read_profiles,
    submit_profile,
)


@contextmanager
def _reference(key: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[PostgresDatabase]:
    url = os.environ[key]
    monkeypatch.setenv("CONNECTION_STRINGS", url)
    db = PostgresDatabase(url)
    catalog = s.catalog_database
    match = catalog.c.name == db.database_name
    try:
        if store().query_read(select(catalog.c.id).where(match)):
            pytest.fail("Use an isolated catalog without the reference database")
        try:
            ingest_catalog(db)
            yield db
        finally:
            store().query_write(catalog.delete().where(match))
    finally:
        db.close()


def _source_hashes(tables: dict[tuple[str, str], str]) -> list[str]:
    hashes = []
    with psycopg.connect(os.environ["PROFILE_TEST_CHINOOK_DSN"]) as conn:
        for schema, name in tables:
            assert not conn.execute(
                "SELECT has_table_privilege(%s, 'INSERT, UPDATE, DELETE, TRUNCATE')",
                (sql.Identifier(schema, name).as_string(conn),),
            ).fetchone()[0]
            hashes.append(
                conn.execute(
                    sql.SQL(
                        "SELECT md5(string_agg(md5(t::text), '' ORDER BY md5(t::text))) FROM {} t"
                    ).format(sql.Identifier(schema, name))
                ).fetchone()[0]
            )
    return hashes


def test_chinook(monkeypatch: pytest.MonkeyPatch) -> None:
    with _reference("PROFILE_TEST_CHINOOK_DSN", monkeypatch) as db:
        tables = _table_ids_by_name(db.database_name)
        assert len(tables) == 11
        track = tables["public", "track"]
        invoice = tables["public", "invoice"]
        baseline = _source_hashes(tables)
        term_id = uuid4().hex
        try:
            for existing in (False, True):
                if existing:
                    monkeypatch.setattr(
                        config, "is_semantic_compilation_enabled", lambda: False
                    )
                    store().query_write(
                        s.term.insert().values(id=term_id, name=term_id)
                    )
                    store().query_write(
                        s.table__term.insert().values(table_id=track, term_id=term_id)
                    )
                    store().query_write(
                        s.catalog_column.update()
                        .where(s.catalog_column.c.table_id == track)
                        .values(
                            sample_values="[1]",
                            distinct_values="[2]",
                            distinct_ratio=0.5,
                        )
                    )
                terms = store().query_read(select(s.term).order_by(s.term.c.id))
                links = select(s.table__term).where(s.table__term.c.term_id == term_id)
                before_links = store().query_read(links)
                columns = store().query_read(
                    select(s.catalog_column).order_by(s.catalog_column.c.id)
                )
                run = submit_profile(
                    list(tables.values()), mode="full", requester="test"
                )
                assert execute_profile(run) == "succeeded"
                rows = read_profiles(run)
                assert len(rows) == 11
                assert all(
                    r["mode"] == "full"
                    and r["metric_version"] == 1
                    and r["snapshot_at"]
                    for r in rows
                )
                counts = {r["table_id"]: r["row_count"] for r in rows}
                assert counts[track] == 3503
                assert counts[invoice] == 412
                assert store().query_read(select(s.term).order_by(s.term.c.id)) == terms
                assert store().query_read(links) == before_links
                assert (
                    store().query_read(
                        select(s.catalog_column).order_by(s.catalog_column.c.id)
                    )
                    == columns
                )
                assert _source_hashes(tables) == baseline
            run = submit_profile([track], requester="test")
            assert execute_profile(run) == "succeeded"
            (sample,) = read_profiles(run)
            assert (sample["mode"], sample["row_count"]) == ("sampled", 1000)
        finally:
            store().query_write(s.term.delete().where(s.term.c.id == term_id))


def test_sqlterrain_ordered_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        contract = json.loads(
            Path(os.environ["PROFILE_TEST_SQLTERRAIN_CATALOG"]).read_text(
                encoding="utf-8"
            )
        )
        tables = _table_ids_by_name(db.database_name)
        columns = _column_ids_by_name(db.database_name)
        assert len(tables) == 201
        assert len(columns) == 895
        assert set(columns) == {
            ("warehouse", table["name"], col["name"])
            for table in contract["tables"]
            for col in table["columns"]
        }

        by_id = {v: k for k, v in columns.items()}
        key = s.catalog_key_member
        groups = defaultdict(list)
        for row in store().query_read(
            select(key)
            .where(key.c.table_id.in_(tables.values()))
            .order_by(key.c.ordinal_position)
        ):
            schema, name, col = by_id[row["column_id"]]
            assert tables[schema, name] == row["table_id"]
            group = groups[name, row["constraint_name"], row["kind"]]
            assert row["ordinal_position"] == len(group) + 1
            group.append((col, by_id.get(row["target_column_id"])))

        pks = {}
        fks = Counter()
        for (name, _, kind), pairs in groups.items():
            if kind == "primary":
                assert name not in pks
                pks[name] = [col for col, _ in pairs]
            else:
                fks[name, tuple(pairs)] += 1
        assert sum(len(parts) > 1 for parts in pks.values()) == 51
        assert fks.total() == 269
        assert sum(n for (_, pairs), n in fks.items() if len(pairs) > 1) == 53
        assert pks == {t["name"]: t["primary_key"] for t in contract["tables"]}
        expected = Counter()
        for table in contract["tables"]:
            for fk in table["foreign_keys"]:
                pairs = tuple(
                    (col, ("warehouse", fk["table"], ref))
                    for col, ref in zip(fk["columns"], fk["references"], strict=True)
                )
                expected[table["name"], pairs] += 1
        assert fks == expected
