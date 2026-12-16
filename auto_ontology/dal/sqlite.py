# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local application engine. Source connectors never use this factory."""

import sqlite3
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import URL, Engine, create_engine, event


class _OrderedValues:
    def __init__(self) -> None:
        self.rows: list[tuple[int, str]] = []

    def step(self, value: str, rank: int | None) -> None:
        self.rows.append((rank if rank is not None else 2**63, value))

    def finalize(self) -> str:
        return json.dumps([value for _, value in sorted(self.rows)])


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
        db.create_function(
            "clock_timestamp",
            0,
            lambda: datetime.now(UTC).replace(tzinfo=None).isoformat(" "),
        )
        db.create_function(
            "merge_refs",
            2,
            lambda a, b: json.dumps(list(dict.fromkeys(json.loads(a) + json.loads(b)))),
        )
        db.create_function(
            "lower",
            1,
            lambda value: value.lower() if value is not None else None,
            deterministic=True,
        )
        db.create_function(
            "concat_ws",
            -1,
            lambda sep, *args: sep.join(str(x) for x in args if x is not None),
        )
        db.create_function(
            "regexp_replace",
            4,
            lambda value, pat, repl, flags: (
                re.sub(pat, repl, value) if value is not None else None
            ),
        )
        db.create_function(
            "array_length",
            2,
            lambda value, axis: len(json.loads(value)) if value else None,
        )
        db.create_function(
            "regexp_split_to_array",
            2,
            lambda value, pat: (
                json.dumps(re.split(pat, value)) if value is not None else None
            ),
        )
        db.create_function(
            "split_part", 3, lambda value, sep, n: value.split(sep)[n - 1]
        )
        db.create_aggregate("ordered_values", 2, _OrderedValues)
        db.create_function("new_uuid", 0, lambda: str(uuid4()))

    return engine


def enable_wal(engine: Engine) -> None:
    with engine.connect() as conn:
        mode = conn.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one()
        if mode != "wal":
            raise RuntimeError("WAL requires a writable local SQLite database")
