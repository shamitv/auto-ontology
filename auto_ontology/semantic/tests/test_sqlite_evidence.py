# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

import sqlite3
from contextlib import closing

from auto_ontology.connectors.sqlite import SQLiteDatabase
from auto_ontology.semantic import sqlite_evidence as evidence


def test_coverage_multiplication_and_deadline(tmp_path, monkeypatch):
    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as source:
        source.executescript("""
        CREATE TABLE orders ("ref""Id");
        INSERT INTO orders VALUES (1),(1),(2),(NULL);
        CREATE TABLE good ("ref""Id");
        INSERT INTO good VALUES (1),(2),(3);
        CREATE TABLE missing ("ref""Id");
        INSERT INTO missing VALUES (1);
        CREATE TABLE duplicate ("ref""Id");
        INSERT INTO duplicate VALUES (1),(1),(2);
        """)
    common = dict(schema_name="main", data_type="INTEGER")
    children = [
        dict(common, id="ref", name='ref"Id', table_id="o", table_name="orders")
    ]
    parents = [
        dict(
            common,
            column_id=t,
            attribute_id=t,
            column_name='ref"Id',
            table_id=t,
            table_name=t,
        )
        for t in ("good", "missing", "duplicate", "excluded")
    ]

    def read():
        return evidence.measure(
            db, children, parents, nominated=set(), crosses=lambda _, t: t == "excluded"
        )["ref"]

    with closing(SQLiteDatabase(f"sqlite://{path}", read_only=True)) as db:
        assert [
            (i["non_null"], i["matched"], i["joined"], i["unique"]) for i in read()
        ] == [(3, 3, 3, True), (3, 2, 2, True), (3, 3, 5, False)]
        monkeypatch.setattr(evidence, "_SNAPSHOT_SECONDS", 0)
        assert all(i["matched"] is None and i["unique"] is None for i in read())
