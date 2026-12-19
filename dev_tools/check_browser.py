# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Serve a temporary seeded wheel instance to the Playwright parent over stdio."""

from contextlib import closing
import json
from pathlib import Path
from http.server import ThreadingHTTPServer
from runpy import run_path
from threading import Thread
import secrets
import sqlite3
from tempfile import TemporaryDirectory

from py_ontology import OntologyService
from py_ontology._storage import open_storage
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.semantic.constants import SEMANTIC_SOURCE


def seed(directory):
    def add(table, **fields):
        return store().query_write(
            table.insert().values(**fields).returning(table.c.id)
        )[0]["id"]

    with open_storage(directory):
        db = add(s.catalog_database, name="demo")
        schema = add(s.catalog_schema, name="public", database_id=db)
        orders = add(
            s.catalog_table, schema_id=schema, name="orders", description="Purchases"
        )
        add(
            s.catalog_column,
            table_id=orders,
            name="id",
            ordinal_position=1,
            data_type="integer",
        )
        term = add(
            s.term, name="Purchase", description="An order", source=SEMANTIC_SOURCE
        )
        store().query_write(
            s.table__term.insert().values(table_id=orders, term_id=term)
        )


def main():
    # Isolated mode deliberately omits the checkout from the import path.
    provider = run_path(str(Path(__file__).with_name("check_workers.py")))["Provider"]
    with (
        TemporaryDirectory() as tmp,
        ThreadingHTTPServer(("127.0.0.1", 0), provider) as server,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        directory = Path(tmp) / "data"
        directory.mkdir(mode=0o700)
        source = Path(tmp) / "source.sqlite"
        with closing(sqlite3.connect(source)) as db:
            db.executescript(
                (Path(__file__).parent / "fixtures/sql/chinook.sql").read_text(
                    encoding="utf-8-sig"
                )
            )
            db.commit()
        seed(directory)
        password = secrets.token_urlsafe(22)
        with OntologyService(
            data_dir=directory,
            port=0,
            admin_email="owner@example.org",
            admin_password=password,
        ) as instance:
            print(
                json.dumps(
                    {
                        "url": instance.url,
                        "password": password,
                        "source": str(source),
                        "endpoint": f"http://127.0.0.1:{server.server_port}/v1",
                    }
                ),
                flush=True,
            )
            input()
        server.shutdown()


if __name__ == "__main__":
    main()
