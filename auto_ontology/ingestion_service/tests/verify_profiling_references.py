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
from auto_ontology.catalog.store.provenance import (
    SourceProperties,
    TextSentinel,
    record_source_assertion,
)
from auto_ontology.catalog.store.schemas import _column_ids_by_name, _table_ids_by_name
from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import config
from auto_ontology.ingestion_service.completeness import (
    MissingPopulation,
    missing_populations,
)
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
                    and r["metric_version"] == 3
                    and r["snapshot_at"]
                    for r in rows
                )
                counts = {r["table_id"]: r["row_count"] for r in rows}
                assert counts[track] == 3503
                assert counts[invoice] == 412
                invoice_row = next(r for r in rows if r["table_id"] == invoice)
                total = next(c for c in invoice_row["columns"] if c["name"] == "total")
                assert total["statistics"]["numeric"]["sum"] == "2328.60"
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


def test_sqlterrain_missing_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """Compare documented meanings to separate SQL controls on the same load."""
    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        tables = _table_ids_by_name(db.database_name)
        columns = _column_ids_by_name(db.database_name)
        definitions = {
            "store_sale_line": (
                "discount_amount",
                SourceProperties(null_meaning="unknown"),
            ),
            "source_item_import": ("sku", SourceProperties(null_meaning="unresolved")),
            "product_mapping": (
                "valid_to",
                SourceProperties(null_meaning="open_interval"),
            ),
            "store_sale_line_promotion": (
                "promotion_code",
                SourceProperties(
                    blank_meaning="blank_field",
                    sentinel=TextSentinel(value="NONE", meaning="explicit_absence"),
                ),
            ),
        }
        selected = []
        for name, (column, properties) in definitions.items():
            table_id = tables["warehouse", name]
            selected.append(table_id)
            record_source_assertion(
                table_id,
                column_id=columns["warehouse", name, column],
                origin="approved_document",
                source="SQLTerrain analyst guide",
                revision="1.2.0",
                properties=properties,
            )
        run = submit_profile(selected, requester="test", mode="full")
        assert execute_profile(run) == "succeeded"
        fields = {
            c["column_id"]: c for row in read_profiles(run) for c in row["columns"]
        }
        interpreted = {}
        for name, (column, _) in definitions.items():
            col = fields[columns["warehouse", name, column]]
            for meaning in col["interpretations"]:
                assert meaning["origin"] == "approved_document"
                assert meaning["unavailable_reason"] is None
                interpreted[meaning["meaning"]] = (
                    meaning["count"],
                    meaning["denominator"],
                )
            assert "defect_count" not in col

        with psycopg.connect(os.environ["PROFILE_TEST_SQLTERRAIN_DSN"]) as control:
            control.execute("SET TRANSACTION READ ONLY")
            control.execute("SET LOCAL search_path = warehouse")
            for meaning, query in (
                (
                    "unknown",
                    "SELECT count(*) - count(discount_amount), count(*) FROM store_sale_line",
                ),
                (
                    "unresolved",
                    "SELECT count(*) - count(sku), count(*) FROM source_item_import",
                ),
                (
                    "open_interval",
                    "SELECT count(*) - count(valid_to), count(*) FROM product_mapping",
                ),
                (
                    "blank_field",
                    "SELECT count(*) FILTER (WHERE promotion_code = ''), count(*) FROM store_sale_line_promotion",
                ),
                (
                    "explicit_absence",
                    "SELECT count(*) FILTER (WHERE promotion_code = 'NONE'), count(*) FROM store_sale_line_promotion",
                ),
            ):
                assert interpreted[meaning] == control.execute(query).fetchone()
                assert interpreted[meaning][0] > 0
            # Test-only relationship control. The worker doesn't assume a line
            # without a child is a retained promotion with a blank code.
            absent, eligible = control.execute("""
                SELECT count(*) FILTER (WHERE p.line_no IS NULL), count(*)
                FROM store_sale_line l LEFT JOIN store_sale_line_promotion p
                USING (source_id,store_id,till_no,trading_date,receipt_no,line_no)
            """).fetchone()
        promo = fields[
            columns["warehouse", "store_sale_line_promotion", "promotion_code"]
        ]
        assert (
            promo["blank_count"]
            == promo["empty_count"]
            == interpreted["blank_field"][0]
        )
        assert promo["missing_count"] == promo["blank_count"]
        assert promo["populated_count"] >= interpreted["explicit_absence"][0]
        assert promo["missing_populations"]["related_rows"]["denominator"] is None
        populations = missing_populations(
            MissingPopulation(*interpreted["blank_field"]),
            related_rows=MissingPopulation(absent, eligible),
        )
        assert populations["fields"]["denominator"] == eligible - absent
        assert populations["related_rows"]["denominator"] == eligible
        assert absent > 0
        end = fields[columns["warehouse", "product_mapping", "valid_to"]]
        assert (
            end["null_count"] == end["missing_count"] == interpreted["open_interval"][0]
        )
        assert {i["meaning"] for i in end["interpretations"]} == {"open_interval"}


def test_sqlterrain_all_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Recompute every field independently from frequency groups on a static load."""
    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        tables = _table_ids_by_name(db.database_name)
        columns = _column_ids_by_name(db.database_name)
        run = submit_profile(list(tables.values()), requester="test", mode="full")
        assert execute_profile(run) == "succeeded"
        profiles = {row["table_id"]: row for row in read_profiles(run)}
        assert len(profiles) == len(tables) == 201
        tested = set()
        with psycopg.connect(os.environ["PROFILE_TEST_SQLTERRAIN_DSN"]) as control:
            control.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            control.execute("SET LOCAL statement_timeout = '120s'")
            for (schema, table), table_id in tables.items():
                relation = sql.Identifier(schema, table)
                profile = profiles[table_id]
                total, unique = control.execute(
                    sql.SQL(
                        "SELECT count(*), (SELECT count(*) FROM (SELECT DISTINCT * FROM {}) d) FROM {}"
                    ).format(relation, relation)
                ).fetchone()
                assert profile["row_count"] == total, table
                assert profile["duplicate_row_count"] == total - unique, table
                for col in profile["columns"]:
                    name = col["name"]
                    assert col["column_id"] == columns[schema, table, name]
                    tested.add(col["column_id"])
                    # The reference schema uses variable-width text exclusively.
                    # Compare with explicit trim characters instead of a regex.
                    text = col["data_type"] == "text"
                    blanks = (
                        sql.SQL(r"""
                        coalesce(sum(n) FILTER (WHERE v=''),0),
                        coalesce(sum(n) FILTER (WHERE v<>'' AND btrim(v,E' \n\t\r\f\013')=''),0)
                    """)
                        if text
                        else sql.SQL("NULL, NULL")
                    )
                    nulls, valid, distinct, repeated, empty, whitespace = (
                        control.execute(
                            sql.SQL("""
                            WITH frequencies AS (SELECT {} AS v, count(*) AS n FROM {} GROUP BY 1)
                            SELECT coalesce(sum(n) FILTER (WHERE v IS NULL),0),
                                   coalesce(sum(n) FILTER (WHERE v IS NOT NULL),0),
                                   count(v), coalesce(sum(n-1) FILTER (WHERE v IS NOT NULL),0),
                                   {}
                            FROM frequencies
                        """).format(sql.Identifier(name), relation, blanks)
                        ).fetchone()
                    )
                    blank = empty + whitespace if text else 0
                    expected = dict(
                        null_count=nulls,
                        non_null_count=valid,
                        distinct_count=distinct,
                        repeated_count=repeated,
                        empty_count=empty,
                        whitespace_count=whitespace,
                        blank_count=blank,
                        missing_count=nulls + blank,
                        populated_count=valid - blank,
                    )
                    assert {k: col[k] for k in expected} == expected, (table, name)
        assert tested == set(columns.values())
        assert len(tested) == 895
