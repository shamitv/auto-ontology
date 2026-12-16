# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run with the installed interpreter in isolated mode, outside the checkout."""

import json
import sqlite3
from contextlib import closing
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import py_ontology
from auto_ontology.dal import local_migrations, session
from auto_ontology.dal.schema_version import head_revision
from auto_ontology.infra.feature_flags import load_registry
from auto_ontology.semantic.domain import load_system_prompt
from auto_ontology.server.users.permissions import permissions_for_role


def main() -> None:
    assert Path(py_ontology.__file__).resolve().is_relative_to(sys.prefix)
    assert py_ontology.__version__ == version("py-ontology")
    assert head_revision()
    assert load_registry()
    assert load_system_prompt()
    assert "connection:manage" in permissions_for_role("admin")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "ontology.sqlite3"
        # Exercise an actual upgrade using only the installed package.
        with session.local_store(path) as engine:
            local_migrations.upgrade(engine, "local_002_application")
            session.store().query_write(
                "INSERT INTO app_configuration (key,value) VALUES ('probe','kept')"
            )
        service = py_ontology.OntologyService(data_dir=directory, port=0)
        with service:
            with urlopen(service.url + "/api/health", timeout=5) as response:
                health = json.load(response)
            assert health["status"] == "ok"
            assert health["version"] == py_ontology.__version__
            assert health["queryable"] is False
            with urlopen(service.url, timeout=5) as response:
                assert py_ontology.__version__ in response.read().decode("utf-8")
        with service:
            with urlopen(service.url + "/api/health", timeout=5) as response:
                assert json.load(response)["status"] == "ok"
        with closing(sqlite3.connect(path)) as db:
            assert (
                db.execute("PRAGMA application_id").fetchone()[0]
                == local_migrations.APPLICATION_ID
            )
            assert (
                db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
                == local_migrations.head()
            )
            assert db.execute(
                "SELECT value FROM app_configuration WHERE key='probe'"
            ).fetchone() == ("kept",)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert len(list((Path(directory) / "backups").glob("*.sqlite3"))) == 1
    print(f"py-ontology {py_ontology.__version__}")


if __name__ == "__main__":
    main()
