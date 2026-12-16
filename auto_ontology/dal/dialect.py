# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Dialect-specific expressions at the application storage boundary."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Table, func
from sqlalchemy.dialects import postgresql, sqlite

from auto_ontology.dal.session import is_local


def insert(table: Table) -> postgresql.Insert | sqlite.Insert:
    return sqlite.insert(table) if is_local() else postgresql.insert(table)


def deadline(interval: timedelta) -> Any:
    if is_local():
        return datetime.now(UTC) + interval
    return func.clock_timestamp() + interval
