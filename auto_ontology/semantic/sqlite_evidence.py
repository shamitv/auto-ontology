# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Directional evidence for relationships on a read-only SQLite source."""

from __future__ import annotations

import re
import time
from typing import Any

from auto_ontology.connectors.base import StatementTimeout
from auto_ontology.connectors.sqlite import SQLiteDatabase, _quote

Row = dict[str, Any]
_IDENTIFIER = re.compile(r"(?:Id|ID|_id|_key|Key|Code|_code)$")
# Cap both individual statements and total time holding a read snapshot.
_STATEMENT_SECONDS = 3
_SNAPSHOT_SECONDS = 30


def _kind(row: Row) -> str:
    declared = (row.get("data_type") or "").upper()
    if "INT" in declared:
        return "integer"
    if any(token in declared for token in ("CHAR", "TEXT", "CLOB", "UUID")):
        return "text"
    return ""


def _ref(row: Row, alias: str) -> tuple[str, str]:
    return (
        f"main.{_quote(row['table_name'])} AS {alias}",
        f"{alias}.{_quote(row.get('column_name') or row['name'])}",
    )


def _read(db: SQLiteDatabase, sql: str, deadline: float) -> tuple[int, ...]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise StatementTimeout(_SNAPSHOT_SECONDS)
    result = db.execute(sql, timeout_s=min(_STATEMENT_SECONDS, remaining))
    return tuple(map(int, result.iloc[0]))


def _profile(db: SQLiteDatabase, row: Row, deadline: float) -> tuple[int, ...]:
    table, key = _ref(row, "t")
    return _read(
        db,
        f"SELECT COUNT(*), COUNT({key}), COUNT(DISTINCT {key}) FROM {table}",
        deadline,
    )


def _join(
    db: SQLiteDatabase, child: Row, parent: Row, deadline: float
) -> tuple[int, ...]:
    source, fk = _ref(child, "c")
    target, pk = _ref(parent, "p")
    # Group by the child value first so duplicate keys cannot inflate coverage.
    # COUNT(p.key) separately measures the actual size of the inner join.
    return _read(
        db,
        f"""
        WITH children AS (
            SELECT {fk} AS val, COUNT(*) AS n FROM {source}
            WHERE {fk} IS NOT NULL GROUP BY {fk}
        ), hits AS (
            SELECT children.n, COUNT({pk}) AS copies
            FROM children LEFT JOIN {target} ON children.val = {pk}
            GROUP BY children.val
        )
        SELECT SUM(CASE WHEN copies > 0 THEN n ELSE 0 END), SUM(n * copies)
        FROM hits
    """,
        deadline,
    )


def measure(
    db: SQLiteDatabase,
    children: list[Row],
    parents: list[Row],
    *,
    nominated: set[str],
    crosses: Any,
) -> dict[str, list[Row]]:
    """Test every compatible alternative before considering any automatic edge.

    For unrelated integer sequences, perfect inclusion can happen by chance.
    Only repeated values supply independent child evidence. Text scanning is
    limited to identifier columns and explicit proposals.
    """
    deadline = time.monotonic() + _SNAPSHOT_SECONDS
    profiles: dict[str, tuple[int, ...] | None] = {}
    result: dict[str, list[Row]] = {}
    with db.read_snapshot():
        for child in children:
            kind = _kind(child)
            if not kind or (
                kind == "text"
                and child["id"] not in nominated
                and not _IDENTIFIER.search(child["name"])
            ):
                continue
            choices = [
                p
                for p in parents
                if p["column_id"] != child["id"]
                and kind == _kind(p)
                and not crosses(child["table_id"], p["table_id"])
            ]
            if not choices:
                continue
            try:
                _, non_null, distinct = _profile(db, child, deadline)
            except StatementTimeout:
                non_null = distinct = None
            if distinct is not None and (distinct < 2 or distinct == non_null):
                continue
            items = []
            for p in choices:
                target = p["column_id"]
                if target not in profiles:
                    try:
                        profiles[target] = _profile(db, p, deadline)
                    except StatementTimeout:
                        profiles[target] = None
                stats = profiles[target]
                unique = (
                    None
                    if stats is None
                    else bool(stats[0] and stats[0] == stats[1] == stats[2])
                )
                matched = joined = None
                if non_null is not None and stats:
                    try:
                        matched, joined = _join(db, child, p, deadline)
                    except StatementTimeout:
                        pass
                if matched is None:
                    reason = "The source check timed out. Coverage is unverified."
                elif matched != non_null or not unique or joined != non_null:
                    # Keep a plausible named candidate visible, but never offer
                    # approval of a lossy join or multiplication of source rows.
                    if (
                        p["column_name"].casefold() != child["name"].casefold()
                        or not matched
                    ):
                        continue
                    reason = "The join loses or multiplies rows, or the target is not a unique key."
                else:
                    reason = "Every non-null value matches once. Values alone do not establish meaning."
                items.append(
                    dict(
                        attribute_id=p["attribute_id"],
                        column_id=target,
                        schema_name=p["schema_name"],
                        table_name=p["table_name"],
                        column_name=p["column_name"],
                        unique=unique,
                        non_null=non_null,
                        distinct_values=distinct,
                        matched=matched,
                        joined=joined,
                        reason=reason,
                    )
                )
            if items:
                result[child["id"]] = items
    return result
