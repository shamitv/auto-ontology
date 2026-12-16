# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local application engine. Source connectors never use this factory."""

import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import URL, Engine, create_engine, event


def local_engine(path: Path) -> Engine:
    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(path.absolute())),
        connect_args={"timeout": 5.0},
        hide_parameters=True,
    )

    @event.listens_for(engine, "connect")
    def configure(db: sqlite3.Connection, _: Any) -> None:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 5000")
        db.create_function("new_uuid", 0, lambda: str(uuid4()))

    return engine


def enable_wal(engine: Engine) -> None:
    with engine.connect() as conn:
        mode = conn.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one()
        if mode != "wal":
            raise RuntimeError("WAL requires a writable local SQLite database")
