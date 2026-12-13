# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Discovery uses profile IDs for eligibility and fresh snapshots for comparisons."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy import select

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import profiling as jobs, schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.infra.feature_flags import is_semantic_fk_db_query_prevented
from ..profiling import _active_snapshot, _scope, _Scope, _Skip
from . import compiler, reconcile, temporal, experiments
from .checks import (
    Check,
    Key,
    Overlap,
    Quality,
    Relationship,
    Side,
    validate_check,
    Reconcile,
    Effective,
    Calendar,
    Replay,
    Promotion,
    Inventory,
    Allocation,
    Experiment,
    Operation,
)

run = s.profiling_run
comparison = s.discovery_comparison
hypothesis = s.discovery_hypothesis
Row = dict[str, Any]


def _profiles(profile_id: str, selected: list[str] | None = None) -> dict[str, Row]:
    p = s.table_profile
    stmt = (
        select(p, run.c.database_id)
        .join(run)
        .where(
            p.c.run_id == profile_id,
            p.c.status == "succeeded",
            run.c.mode == "full",
            run.c.metric_version == 3,
            run.c.discovery_profile_id.is_(None),
            run.c.status.in_(("succeeded", "partial")),
        )
    )
    if selected is not None:
        stmt = stmt.where(p.c.table_id.in_(selected))
    rows = {r["table_id"]: r for r in store().query_read(stmt)}
    if not rows or selected is not None and len(rows) != len(selected):
        raise ValueError("Successful full profiles required")
    return rows


def _resolve(profiles: dict[str, Row]) -> dict[str, _Scope]:
    scopes = {}
    for tid, row in profiles.items():
        scope = _scope(row["database_id"], tid, 3)
        if scope.fingerprint != row["fingerprint"]:
            raise _Skip("scope_changed")
        scopes[tid] = scope
    if len({s.dsn for s in scopes.values()}) != 1:
        raise _Skip("connection_changed")
    return scopes


def _defaults(scopes: dict[str, _Scope]) -> list[Check]:
    """Probe ordered declarations, then documented business IDs with qualifiers."""
    ids = {cid: tid for tid, scope in scopes.items() for cid in scope.eligible.values()}
    member = s.catalog_key_member
    groups = defaultdict(list)
    for m in store().query_read(
        select(member)
        .where(member.c.table_id.in_(scopes))
        .order_by(
            member.c.table_id, member.c.constraint_name, member.c.ordinal_position
        )
    ):
        groups[m["table_id"], m["kind"], m["constraint_name"]].append(m)
    checks: list[Check] = [Quality(table=t) for t in scopes]
    for (tid, kind, _), group in groups.items():
        cols = [r["column_id"] for r in group]
        if not all(c in ids for c in cols):
            continue
        if kind == "primary":
            checks.append(Key(table=tid, columns=cols))
        else:
            target = [r["target_column_id"] for r in group]
            if all(c in ids for c in target):
                checks.append(
                    Relationship(
                        left=Side(table=tid, keys=cols),
                        right=Side(table=ids[target[0]], keys=target),
                    )
                )
    a = s.catalog_source_assertion
    documented = defaultdict(set)
    for assertion in store().query_read(
        select(a.c.column_id, a.c.properties).where(
            a.c.table_id.in_(scopes),
            a.c.origin == "approved_document",
            a.c.column_id.is_not(None),
            a.c.properties.has_key("key_role"),
        )
    ):
        documented[assertion["column_id"]].add(assertion["properties"]["key_role"])
    for tid, scope in scopes.items():
        dim = scope.dimensions
        qualifiers = [
            k
            for k, d in dim.items()
            if d.role in ("source", "location", "period") and k in ids
        ]
        for col in scope.eligible.values():
            roles = documented.get(col, set())
            if len(roles) > 1:
                continue
            business = roles == {"business"} or (
                col in dim and dim[col].role == "business_key"
            )
            if business or roles:
                extensions = [q for q in qualifiers if q != col] if business else []
                if len(extensions) <= 5:
                    checks.append(
                        Key(
                            table=tid,
                            columns=[col],
                            qualifiers=extensions,
                            role=next(iter(roles))
                            if roles and not business
                            else "candidate",
                        )
                    )
    return checks


def _compile(
    check: Check, scopes: dict[str, _Scope], operations: list[Operation] | None = None
) -> compiler.Query:
    q = compiler.Query(scopes)
    if isinstance(check, Quality):
        q.table(check.table)
    elif isinstance(check, Key):
        compiler.keys(q, check)
    elif isinstance(check, (Relationship, Overlap)):
        compiler.relationship(q, check)
    elif isinstance(check, Allocation):
        reconcile.allocation(q, check)
    elif isinstance(check, Reconcile):
        reconcile.compare(q, check)
    elif isinstance(check, Effective):
        temporal.effective(q, check)
    elif isinstance(check, Calendar):
        temporal.calendar(q, check)
    elif isinstance(check, Replay):
        temporal.replay(q, check)
    elif isinstance(check, Promotion):
        reconcile.promotion(q, check)
    elif isinstance(check, Inventory):
        reconcile.inventory(q, check)
    elif isinstance(check, Experiment):
        experiments.compile_experiment(
            q, check, operations or check.alternatives or ["sum", "latest"]
        )
    else:
        raise ValueError("Unsupported check")
    return q


def submit_discovery(
    profile_id: str,
    *,
    requester: str,
    table_ids: list[str] | None = None,
    checks: list[Check] | None = None,
    model_proposals: bool = False,
) -> str:
    if not requester.strip():
        raise ValueError("Requester required")
    profiles = _profiles(profile_id, table_ids)
    scopes = _resolve(profiles)
    if checks is None:
        checks = _defaults(scopes)
    if not checks:
        raise ValueError("No checks selected")
    pending = []
    for position, item in enumerate(checks):
        check = validate_check(item)
        if (
            isinstance(check, Experiment)
            and not check.alternatives
            and not model_proposals
        ):
            raise ValueError("Alternatives or model proposals required")
        q = _compile(check, scopes)
        pending.append(
            dict(
                position=position,
                request=check.model_dump(mode="json"),
                table_ids=sorted(q.used),
                rule_version=1,
            )
        )
    with write_transaction():
        rid = store().query_write(
            run.insert()
            .values(
                discovery_profile_id=profile_id,
                model_proposals=model_proposals,
                requester=requester,
                database_id=next(iter(profiles.values()))["database_id"],
                mode="full",
                metric_version=3,
                table_ids=list(profiles),
            )
            .returning(run.c.id)
        )[0]["id"]
        store().query_write(
            comparison.insert().values([dict(row, run_id=rid) for row in pending])
        )
    return rid


def _quality(row: Row) -> Row:
    n = row["row_count"]
    findings = []
    for col in jobs.column_counts(row["run_id"], row["table_id"]):
        v = n - col["null_count"]
        d = col["distinct_count"]
        numeric = col["statistics"].get("numeric")
        result = dict(
            column_id=col["column_id"],
            non_null=v,
            distinct=d,
            possible_category=d is not None and 2 <= d <= 25 and 10 * d <= v,
            candidate_key=bool(n and d == v == n and not col["blank_count"]),
        )
        if numeric:
            result.update(
                finite=numeric["finite_count"],
                outliers=numeric.get("outliers")
                or {
                    "unavailable_reason": numeric.get(
                        "unavailable_reason", "rescan_required"
                    )
                },
            )
        findings.append(result)
    return dict(
        population=n,
        columns=findings,
        category_limits=[2, 25],
        max_distinct_ratio="0.1",
    )


def _evaluate(
    job: Row,
    item: Row,
    profiles: dict[str, Row],
    scopes: dict[str, _Scope],
    q: compiler.Query,
    check: Check,
) -> tuple[Row, list[Row]]:
    digest = sha256()
    if isinstance(check, Quality):
        row = profiles[check.table]
        return dict(snapshot_at=row["snapshot_at"], observations=_quality(row)), []
    answers = []
    with (
        closing(PostgresDatabase(next(iter(scopes.values())).dsn)) as source,
        _active_snapshot(job, source, statements=item["statements"] - 1) as snap,
    ):
        for tid, scope in scopes.items():
            if source.database_name != scope.database:
                raise _Skip("connection_changed")
            at, live = snap._table_shape(scope.schema, scope.table, scope.columns)
            expected = {
                c["column_id"]: c["data_type"]
                for c in jobs.column_counts(job["discovery_profile_id"], tid)
            }
            if {
                scope.eligible[c["name"]]: c["data_type"]
                for c in live
                if c["name"] in scope.eligible
            } != expected:
                raise _Skip("scope_changed")
        for statement, args in q.statements:
            if not jobs.can_dispatch(job["id"]):
                raise _Skip("cancelled")
            digest.update(statement.encode())
            answers.append(snap._one(sql.SQL(statement), args)[0])
    alternatives = []
    if isinstance(check, Key):
        observations = compiler.assess_keys(answers[0])
    elif isinstance(check, (Relationship, Overlap)):
        observations = compiler.assess_join(answers[0])
    elif isinstance(check, Allocation):
        observations, alternatives = reconcile.witnesses(answers[0])
    elif isinstance(check, Reconcile) and check.left_date:
        observations, alternatives = reconcile.reporting_policies(check, answers[0])
    elif isinstance(check, Experiment):
        observations, alternatives = experiments.decide(
            check, item["operations"], answers, item["model_status"]
        )
    else:
        observations = answers[0]
    if isinstance(check, (Key, Relationship)):
        observations["declarations"] = _declarations(check)
    return dict(
        observations=observations, snapshot_at=at, query_hash=digest.hexdigest()
    ), alternatives


def _declarations(check: Key | Relationship) -> list[str]:
    """Keep authoritative ordered constraints distinct from observed candidates."""
    m = s.catalog_key_member
    if isinstance(check, Key):
        table, kind = check.table, "primary"
        expected = [(col, None) for col in check.columns]
    else:
        table, kind = check.left.table, "foreign"
        expected = list(zip(check.left.keys, check.right.keys, strict=True))
    groups = defaultdict(list)
    for row in store().query_read(
        select(m)
        .where(m.c.table_id == table, m.c.kind == kind)
        .order_by(m.c.constraint_name, m.c.ordinal_position)
    ):
        groups[row["constraint_name"]].append(
            (row["column_id"], row["target_column_id"])
        )
    return [name for name, pairs in groups.items() if pairs == expected]


def _publish(
    item: Row, scopes: dict[str, _Scope], result: Row, alternatives: list[Row]
) -> None:
    with write_transaction():
        if not jobs.can_dispatch(item["run_id"]):
            return
        col = s.catalog_column
        store().query_write(
            select(col.c.id)
            .where(col.c.table_id.in_(item["table_ids"]))
            .order_by(col.c.id)
            .with_for_update()
        )
        if (
            _resolve(_profiles(item["discovery_profile_id"], item["table_ids"]))
            != scopes
        ):
            raise _Skip("scope_changed")
        saved = store().query_write(
            comparison.update()
            .where(comparison.c.id == item["id"], comparison.c.status == "running")
            .values(status="succeeded", **result)
            .returning(comparison.c.id)
        )
        if saved and alternatives:
            store().query_write(
                hypothesis.insert().values(
                    [dict(a, comparison_id=item["id"]) for a in alternatives]
                )
            )


def _items(run_id: str) -> list[Row]:
    return store().query_read(
        select(comparison, run.c.discovery_profile_id)
        .join(run)
        .where(comparison.c.run_id == run_id)
        .order_by(comparison.c.position)
    )


def execute_discovery(run_id: str) -> str:
    job = jobs.claim_run(run_id, discovery=True)
    if not job:
        return jobs.run_status(run_id)
    return _run_discovery(job)


def _run_discovery(job: Row) -> str:
    """Execute a job already claimed by this worker."""
    run_id = job["id"]
    remaining = (job["execution_options"] or {}).get("statement_budget", 100)
    try:
        for item in _items(run_id):
            if not jobs.can_dispatch(run_id):
                break
            status = "failed"
            try:
                profiles = _profiles(job["discovery_profile_id"], item["table_ids"])
                scopes = _resolve(profiles)
                check = validate_check(item["request"])
                if (
                    not isinstance(check, Quality)
                    and is_semantic_fk_db_query_prevented()
                ):
                    raise _Skip("probes_disabled")
                operations = []
                if isinstance(check, Experiment):
                    operations = list(check.alternatives)
                    item["model_status"] = "disabled"
                    if job["model_proposals"]:
                        proposed, item["model_status"] = experiments.propose(
                            check, profiles, compiler.Query(scopes)
                        )
                        operations.extend(op for op in proposed if op not in operations)
                        if _resolve(profiles) != scopes:
                            raise _Skip("scope_changed")
                    if not operations:
                        raise _Skip(item["model_status"])
                    item["operations"] = operations
                q = _compile(check, scopes, operations)
                # Reserve the connector database identity read, a lock and
                # shape check per table, then every alternative and control.
                cost = 1 + 2 * len(scopes) + len(q.statements) if q.statements else 0
                if cost > remaining:
                    raise _Skip("statement_budget")
                if not jobs.begin_comparison(run_id, item["id"], cost):
                    continue
                remaining -= cost
                item["statements"] = cost
                result, alternatives = _evaluate(job, item, profiles, scopes, q, check)
                _publish(item, scopes, result, alternatives)
                continue
            except _Skip as exc:
                status = "skipped"
                reason = str(exc)
            except (TimeoutError, psycopg.errors.QueryCanceled):
                reason = "timeout"
            except (
                LookupError,
                psycopg.errors.InsufficientPrivilege,
                psycopg.errors.UndefinedTable,
            ):
                reason = "source_unavailable"
            except Exception:
                reason = "comparison_error"
            with write_transaction():
                if jobs.can_dispatch(run_id):
                    store().query_write(
                        comparison.update()
                        .where(comparison.c.id == item["id"])
                        .values(status=status, failure_category=reason)
                    )
    finally:
        jobs.finish_run(run_id)
    return jobs.run_status(run_id)


def read_findings(run_id: str) -> list[Row]:
    result = []
    for item in _items(run_id):
        try:
            _resolve(_profiles(item["discovery_profile_id"], item["table_ids"]))
        except (_Skip, ValueError):
            item = dict(
                id=item["id"], status="withheld", failure_category="scope_changed"
            )
        result.append(item)
    return result
