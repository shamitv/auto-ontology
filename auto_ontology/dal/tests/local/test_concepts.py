# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Glossary publication, dependency and access invariants in packaged SQLite."""

from pathlib import Path

from sqlalchemy import select

from auto_ontology.dal import application as app, local_migrations, session
from auto_ontology.dal.session import store
from auto_ontology.dal.tests.local.test_documentation import _seed
from py_ontology._storage import open_storage


def test_concepts_upgrade_preserves_previous_approvals(tmp_path: Path) -> None:
    with session.local_store(tmp_path / "ontology.sqlite3") as engine:
        local_migrations.upgrade(engine, "local_009_provenance")
        _seed()
        store().query_write(
            app.documentation_decisions.insert().values(
                database_id="db",
                generation=1,
                target_id="plan",
                version="first",
                event={"action": "approve"},
            )
        )
    with open_storage(tmp_path):
        read = store().query_read
        assert not read(select(app.documentation_concepts))
        assert not read(select(app.concept_revisions))
        assert not read(select(app.concept_imports))
        assert read(select(app.documentation_decisions))[0]["version"] == "first"
