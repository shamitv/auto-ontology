# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Dialect-specific expressions at the application storage boundary."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import JSON, Table, func, any_, literal, select
from sqlalchemy.dialects import postgresql, sqlite

from auto_ontology.dal.session import is_local


def insert(table: Table) -> postgresql.Insert | sqlite.Insert:
    return sqlite.insert(table) if is_local() else postgresql.insert(table)


def deadline(interval: timedelta) -> Any:
    if is_local():
        return datetime.now(UTC) + interval
    return func.clock_timestamp() + interval


def collect(expr: Any) -> Any:
    """Aggregate a column as a typed list on either backend."""
    if is_local():
        return func.json_group_array(expr, type_=JSON)
    return func.array_agg(expr)


def includes(column: Any, values: Any) -> Any:
    """Membership in a stored list, including correlated arrays."""
    if is_local():
        elements = func.json_each(values).table_valued("value")
        return column.in_(select(elements.c.value))
    return column == any_(values)


def matches_ids(column: Any, ids: list[str]) -> Any:
    # One bind even for large imports.
    if is_local():
        return includes(column, literal(ids, JSON))
    return includes(column, literal(ids, postgresql.ARRAY(column.type)))


def overlaps(column: Any, ids: list[str]) -> Any:
    if is_local():
        elements = func.json_each(column).table_valued("value")
        return select(1).where(elements.c.value.in_(ids)).exists()
    return column.op("&&")(ids)


def json_text(column: Any, *keys: str) -> Any:
    if is_local():
        return func.json_extract(column, "$." + ".".join(keys))
    for key in keys:
        column = column[key]
    return column.astext
