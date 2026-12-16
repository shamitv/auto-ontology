# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Independent packaged SQLite history, run inside a single explicit transaction."""

from contextlib import contextmanager
from functools import cache
from importlib.resources import as_file, files
from collections.abc import Iterator

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine

APPLICATION_ID = 0x50594F4E  # PYON


@contextmanager
def history() -> Iterator[Config]:
    with as_file(files("auto_ontology.dal") / "migrations_sqlite") as directory:
        config = Config()
        config.set_main_option("script_location", str(directory).replace("%", "%%"))
        yield config


def head() -> str:
    return _packaged_revision()


@cache
def _packaged_revision() -> str:
    with history() as config:
        revision = ScriptDirectory.from_config(config).get_current_head()
        if revision is None:
            raise RuntimeError("Missing packaged SQLite migration history")
        return revision


def upgrade(engine: Engine, target: str = "head") -> None:
    with history() as config, engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        config.attributes["connection"] = connection
        command.upgrade(config, target)
        if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
            raise RuntimeError("SQLite migration left broken foreign keys")
        expected = head() if target == "head" else target
        if (
            connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one()
            != expected
        ):
            raise RuntimeError("SQLite migration failed to reach its target")
