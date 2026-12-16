# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Source dialect and file are independent of the instance database."""

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from auto_ontology.catalog.write import populate_tabular_data
from auto_ontology.dal import schema as s, session


def test_pagila_catalog(local: Engine, pagila: dict[str, Any]) -> None:
    for _ in range(2):
        populate_tabular_data(pagila, num_workers=2, dialect="postgres")
        with local.connect() as db:
            assert len(db.scalars(select(s.catalog_table.c.id)).all()) == 26
            assert db.scalar(
                select(s.catalog_table.c.pk).where(
                    s.catalog_table.c.name == "film_actor"
                )
            ) == ["actor_id", "film_id"]
    assert not session.store().query_read("PRAGMA foreign_key_check")


def test_chinook_catalog(local: Engine, chinook: Path) -> None:
    from auto_ontology.connectors.registry import create_connector
    from auto_ontology.catalog.extract import extract_tabular_db_data

    source = create_connector(f"sqlite:///{chinook}")
    try:
        data = extract_tabular_db_data(source)
        populate_tabular_data(data, num_workers=2, dialect=source.dialect)
    finally:
        source.close()
    assert len(session.store().query_read("SELECT id FROM catalog_table")) == 11
