# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Compile the reviewed reading at its original grain and execute on live data."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any

from psycopg import sql

from auto_ontology.connectors.postgres import PostgresDatabase, ProfileSnapshot
from auto_ontology.dal import profiling as jobs
from auto_ontology.infra.feature_flags import get_sql_query_timeout_seconds
from . import experiments
from .checks import Experiment
from .compiler import Query, complete, measure
from .reconcile import key_names, project
from .worker import _profiles, _resolve

Row = dict[str, Any]
_MAX_ROWS = 100


def digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def source_query(contract: Row) -> Query:
    check = Experiment.model_validate(contract["request"])
    ids = [check.left.table, check.right.table, check.population.table]
    return Query(_resolve(_profiles(contract["profile_id"], ids)))


def _window(contract: Row, month: date | None) -> tuple[date | None, date | None]:
    start, end = (
        date.fromisoformat(contract[k]) if contract[k] else None
        for k in ("valid_from", "valid_until")
    )
    if month is not None:
        following = (month + timedelta(days=32)).replace(day=1)
        if (
            month.day != 1
            or not contract["request"]["event_date"]
            or start
            and month < start
            or end
            and following > end
        ):
            raise ValueError("Outside approved month")
        return month, following
    return start, end


def reviewed_sql(q: Query, contract: Row, month: date | None = None) -> str:
    """Build SQL from validated bindings only. Never execute SQL read from storage."""
    check = Experiment.model_validate(contract["request"])
    updates, pop = check.left, check.population
    cols = q.cols(updates.table, updates.keys)
    issuer, seq = q.cols(updates.table, [check.issuer, check.sequence])
    message = q.cols(updates.table, check.message)
    amount = measure(q.col(updates.table, updates.amount))
    pcols = q.cols(pop.table, pop.keys)
    status = q.col(pop.table, check.status)
    keys = ",".join(key_names(updates))
    operation = contract["formula"]["operation"]
    expression = experiments.READINGS[operation]
    # Values are typed and quoted by the driver. No question text enters SQL.
    target = sql.Literal(check.target_status).as_string()
    owner = sql.Literal(contract["issuer_hash"]).as_string()
    start, end = _window(contract, month)
    window = "true"
    if check.event_date:
        day = q.col(updates.table, check.event_date)
        window = f"{day} IS NOT NULL"
        if start:
            window += f" AND {day} >= {sql.Literal(start).as_string()}"
        if end:
            window += f" AND {day} < {sql.Literal(end).as_string()}"
    # Check message copies and the entire key before filtering on the issuer
    # or interval. A replay or a key spanning issuers cannot become a partial sum.
    statement = f"""WITH events AS (
        SELECT {project(cols)}, {seq} AS seq, {amount} AS v,
            count(*) OVER (PARTITION BY {",".join(message)}) AS copies,
            {complete(list(dict.fromkeys(cols + message + [issuer, seq])))} AS valid,
            (encode(sha256(convert_to({issuer}::text,'UTF8')),'hex')={owner}
                AND ({window})) IS TRUE AS inside
        FROM {q.table(updates.table)}
    ), readings AS (
        SELECT {keys}, bool_or(inside) AS applies,
            bool_and(valid AND inside AND copies=1 AND v IS NOT NULL)
                AND count(DISTINCT seq)=count(*) AS valid, {expression} AS value
        FROM events GROUP BY {keys}
    ), targets AS (
        SELECT {project(pcols)}, count(*) AS records,
            bool_or({status}::text={target}) AS wanted
        FROM {q.table(pop.table)} GROUP BY {",".join(pcols)}
    )
    SELECT {keys}, CASE WHEN valid AND records=1 THEN value::text END AS quantity
    FROM readings JOIN targets USING ({keys})
    WHERE wanted AND applies ORDER BY {keys} LIMIT {_MAX_ROWS + 1}"""
    q.add(statement)
    return statement


def _check_controls(snap: ProfileSnapshot, q: Query, contract: Row) -> Row:
    """Retest the full set of alternatives, independently of stored predictions."""
    check = Experiment.model_validate(contract["request"])
    operations = contract["operations"]
    controls = Query(q.scopes)
    experiments.compile_experiment(controls, check, operations)
    scores = [
        snap._one(sql.SQL(stmt), params)[0] for stmt, params in controls.statements
    ]
    observed, _ = experiments.decide(check, operations, scores, "disabled")
    if (
        observed.get("operation") != contract["formula"]["operation"]
        or scores[0]["issuer_hash"] != contract["issuer_hash"]
        or scores[0]["period_start"] != contract["period_start"]
    ):
        raise ValueError("Control evidence changed")
    return {**observed, "targets": scores[0]["targets"]}


def calculate(
    definition: Row,
    connector: PostgresDatabase,
    *,
    issuer: str | None,
    month: date | None,
) -> Row:
    contract = definition["contract"]
    q = source_query(contract)
    dsn = next(iter(q.scopes.values())).dsn
    if (
        not isinstance(connector, PostgresDatabase)
        or connector.database_name != contract["database_name"]
        or not connector.matches_connection(dsn)
        or issuer is not None
        and digest(issuer) != contract["issuer_hash"]
        or contract["period_start"]
        and str(month) != contract["period_start"]
        or (contract["valid_from"] or contract["valid_until"])
        and month is None
    ):
        raise ValueError("Incompatible calculation scope")
    statement = reviewed_sql(q, contract, month)
    with connector.profiling_snapshot(
        timeout_s=min(get_sql_query_timeout_seconds(), 120), statements=16
    ) as snap:
        for tid, scope in q.scopes.items():
            _, live = snap._table_shape(scope.schema, scope.table, scope.columns)
            expected = {
                c["column_id"]: c["data_type"]
                for c in jobs.column_counts(contract["profile_id"], tid)
            }
            if {
                scope.eligible[c["name"]]: c["data_type"]
                for c in live
                if c["name"] in scope.eligible
            } != expected:
                raise ValueError("Source schema changed")
        control = _check_controls(snap, q, contract)
        cursor = snap._execute(sql.SQL(statement))
        names = [column.name for column in cursor.description]
        rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    if not 1 <= len(rows) <= _MAX_ROWS or any(
        row["quantity"] is None or not Decimal(row["quantity"]).is_finite()
        for row in rows
    ):
        raise ValueError("Incomplete or ambiguous result")
    if control["targets"] == 1 and (
        len(rows) != 1 or Decimal(control["prediction"]) != Decimal(rows[0]["quantity"])
    ):
        raise ValueError("Independent result mismatch")
    if (month is None or contract["period_start"]) and len(rows) != control["targets"]:
        raise ValueError("Incomplete population")
    return dict(
        sql=statement,
        rows=rows,
        sliced=False,
        unit=contract["unit"],
        interpretation=contract["formula"]["operation"],
        version=definition["definition_hash"],
    )
