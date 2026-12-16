# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Bind reviewed measures to full PostgreSQL comparisons and their dependencies."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import timezone

from psycopg import sql
from sqlalchemy import func, select
from auto_ontology.dal.dialect import json_text, overlaps

from auto_ontology.catalog.segments import UNIT_NAMES, UNIT_ROLES
from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.dal.tags import PII_TAG_NAME
from auto_ontology.infra.feature_flags import is_flag_enabled
from auto_ontology.ingestion_service.discovery.checks import (
    Effective,
    Relationship,
    validate_check,
)
from auto_ontology.ingestion_service.discovery.definitions import _digest, _term
from auto_ontology.ingestion_service.discovery.worker import (
    Row,
    _compile,
    _profiles,
    _resolve,
)
from auto_ontology.ingestion_service.profiling import _Skip, _Scope
from .models import (
    ConstraintCandidate,
    Conflict,
    ConstraintDraft,
    ConstraintMeasure,
    ConstraintBinding,
    SqlConstraint,
)

comparison, run = s.discovery_comparison, s.profiling_run
FINDINGS = (
    select(comparison, run.c.database_id, run.c.discovery_profile_id)
    .join(run)
    .where(
        run.c.status.in_(("succeeded", "partial")),
        run.c.mode == "full",
        run.c.metric_version == 3,
        comparison.c.status == "succeeded",
        comparison.c.rule_version == 1,
        comparison.c.snapshot_at.is_not(None),
        json_text(comparison.c.request, "kind").in_(("relationship", "effective")),
    )
)


def finding(ident: str, *, lock: bool = False) -> Row:
    stmt = FINDINGS.where(comparison.c.id == ident)
    rows = store().query_read(stmt.with_for_update(of=comparison) if lock else stmt)
    if not rows:
        raise LookupError("Constraint evidence unavailable")
    return rows[0]


def _cardinality(check: Relationship | Effective, obs: Row) -> str:
    if isinstance(check, Effective):
        if (
            check.time_basis != "instant"
            or not obs["single"]
            or obs["multiple"]
            or obs["invalid_intervals"]
            or obs["overlaps"]
            or obs["disagreements"]
        ):
            raise Conflict("effective_interval_changed")
        # Many events can fall into one version interval.
        return "one_to_many"
    child, parent = obs["left"], obs["right"]
    if (
        not child["matched"]
        or child["multiple"]
        or parent.get("duplicate_keys")
        or parent["complete"] != parent["rows"]
    ):
        raise Conflict("parent_key_not_unique_or_incomplete")
    if parent["multiple"] or child.get("duplicate_keys"):
        return "one_to_many"
    return "one_to_one"


def _newer_evidence(
    item: Row, check: Relationship | Effective, cardinality: str
) -> None:
    """Only contradictory full observations invalidate a reviewed dependency."""
    parent, child = check.right, check.left
    # The event key alone needn't identify a version. The interval does.
    unique = {parent.table: set(parent.keys)}
    if isinstance(check, Effective):
        unique[parent.table].add(check.start)
    elif cardinality == "one_to_one":
        unique[child.table] = set(child.keys)
    p, c = s.table_profile, s.column_profile
    profiles = store().query_read(
        select(
            p.c.table_id,
            p.c.row_count,
            p.c.duplicate_row_count,
            c.c.column_id,
            c.c.distinct_count,
            c.c.null_count,
            c.c.blank_count,
        )
        .select_from(p.join(run).join(c))
        .where(
            run.c.database_id == item["database_id"],
            run.c.mode == "full",
            run.c.discovery_profile_id.is_(None),
            p.c.status == "succeeded",
            p.c.snapshot_at > item["snapshot_at"],
            c.c.column_id.in_(set.union(*unique.values())),
        )
    )
    for profile in profiles:
        keys = unique[profile["table_id"]]
        if (
            profile["duplicate_row_count"]
            or (
                profile["table_id"] == parent.table
                and (profile["null_count"] or profile["blank_count"])
            )
            or (
                len(keys) == 1
                and profile["distinct_count"] is not None
                and profile["distinct_count"]
                < profile["row_count"] - profile["null_count"]
            )
        ):
            raise Conflict("key_uniqueness_changed")

    newer = store().query_read(
        select(comparison.c.request, comparison.c.observations)
        .join(run)
        .where(
            run.c.database_id == item["database_id"],
            run.c.mode == "full",
            comparison.c.status == "succeeded",
            comparison.c.snapshot_at > item["snapshot_at"],
            overlaps(comparison.c.table_ids, item["table_ids"]),
            json_text(comparison.c.request, "kind").in_(("key", check.kind)),
        )
    )
    pairs = set(zip(child.keys, parent.keys, strict=True))
    for row in newer:
        req, obs = row["request"], row["observations"]
        if req["kind"] == "key":
            keys = unique.get(req["table"])
            if any(
                not group["segmented"]
                and set(group["members"]) == keys
                and (group["missing"] or group["collisions"])
                for group in obs["candidates"]
            ):
                raise Conflict("key_uniqueness_changed")
            continue
        left, right = req["left"], req["right"]
        if isinstance(check, Relationship) and left["table"] == parent.table:
            left, right = right, left
            obs = dict(left=obs["right"], right=obs["left"])
        if (
            left["table"] != child.table
            or right["table"] != parent.table
            or set(zip(left["keys"], right["keys"], strict=True)) != pairs
        ):
            continue
        if isinstance(check, Effective) and any(
            req[key] != getattr(check, key)
            for key in ("start", "end", "event_time", "time_basis")
        ):
            continue
        if _cardinality(check, obs) != cardinality and cardinality == "one_to_one":
            raise Conflict("cardinality_changed")


@dataclass
class Evidence:
    item: Row
    check: Relationship | Effective
    scopes: dict[str, _Scope]
    candidate: ConstraintCandidate
    kinds: dict[str, str | None]


def evidence(item: Row) -> Evidence:
    check = validate_check(item["request"])
    if (
        not isinstance(check, (Relationship, Effective))
        or check.left.table == check.right.table
        or set(item["table_ids"]) != {check.left.table, check.right.table}
    ):
        raise ValueError("A supported relationship comparison is required")
    cardinality = _cardinality(check, item["observations"])
    target, tag = s.tag_target, s.tag
    pii = (
        select(target)
        .join(tag)
        .where(func.lower(func.trim(tag.c.name)) == PII_TAG_NAME.lower())
    )
    if store().query_read(pii.where(target.c.table_id.in_(item["table_ids"]))):
        raise Conflict("restricted_table")
    profile_id = item["discovery_profile_id"]
    profiles = _profiles(profile_id, item["table_ids"])
    if any(p["database_id"] != item["database_id"] for p in profiles.values()):
        raise Conflict("source_changed")
    try:
        scopes = _resolve(profiles)
    except _Skip as exc:
        raise Conflict(str(exc)) from None
    _newer_evidence(item, check, cardinality)
    parent, child = check.right, check.left
    columns = {cid: name for name, cid in scopes[parent.table].eligible.items()}
    child_columns = {cid: name for name, cid in scopes[child.table].eligible.items()}
    cp = s.column_profile
    kinds = {
        r["column_id"]: r["kind"]
        for r in store().query_read(
            select(
                cp.c.column_id, json_text(cp.c.statistics, "kind").label("kind")
            ).where(cp.c.run_id == profile_id, cp.c.table_id == parent.table)
        )
    }
    link, term = s.table__term, s.term
    terms = [
        ConstraintBinding(**r)
        for r in store().query_read(
            select(term.c.id, term.c.name)
            .join(link)
            .where(
                link.c.table_id == parent.table,
                term.c.id.not_in(
                    select(link.c.term_id).where(
                        link.c.table_id.not_in(item["table_ids"])
                    )
                ),
                ~pii.where(target.c.term_id == term.c.id).exists(),
            )
            .order_by(term.c.name)
        )
    ]
    candidate = ConstraintCandidate(
        comparison_id=item["id"],
        profile_id=profile_id,
        parent=ConstraintBinding(id=parent.table, name=scopes[parent.table].table),
        child=ConstraintBinding(id=child.table, name=scopes[child.table].table),
        parent_keys=[columns[k] for k in parent.keys],
        child_keys=[child_columns[k] for k in child.keys],
        cardinality=cardinality,
        measures=[
            ConstraintMeasure(id=cid, name=name, terms=terms)
            for cid, name in columns.items()
            if kinds.get(cid) == "numeric" and cid not in parent.keys
        ],
        columns=[ConstraintBinding(id=cid, name=name) for cid, name in columns.items()],
    )
    return Evidence(item, check, scopes, candidate, kinds)


def contract(draft: ConstraintDraft, ev: Evidence, *, lock: bool = False) -> Row:
    item, candidate, check = ev.item, ev.candidate, ev.check
    parent, child = ev.scopes[check.right.table], ev.scopes[check.left.table]
    measure = next((m for m in candidate.measures if m.id == draft.measure_id), None)
    if measure is None:
        raise ValueError("Expected a numeric parent measure")
    if draft.term_id not in {t.id for t in measure.terms}:
        raise ValueError("Expected a participating parent term")
    if draft.join_policy == "allow" and candidate.cardinality != "one_to_one":
        raise ValueError("Repeating details require preaggregation or prohibition")
    if draft.date_column_id and ev.kinds.get(draft.date_column_id) not in (
        "date",
        "timestamp",
        "timestamptz",
    ):
        raise ValueError("Expected a date or timestamp column")
    units = {cid for name, cid in parent.eligible.items() if name.lower() in UNIT_NAMES}
    units.update(
        cid for cid, dim in parent.dimensions.items() if dim.role in UNIT_ROLES
    )
    if units - {draft.unit_column_id}:
        raise ValueError("Bind the parent unit column")
    fields = [
        draft.measure_id,
        draft.issuer_column_id,
        draft.date_column_id,
        draft.unit_column_id,
    ]
    present = [key for key in fields if key]
    columns = {c.id: c.name for c in candidate.columns}
    if len(present) != len(set(present)) or set(present) - columns.keys():
        raise ValueError("Bind distinct eligible columns on the parent")
    term = _term(draft.term_id, [check.right.table], lock)
    if not set(term["table_ids"]) <= set(item["table_ids"]):
        raise ValueError("Term is bound outside the reviewed tables")
    temporal = {}
    if isinstance(check, Effective):
        temporal = dict(
            event_column=next(
                n for n, cid in child.eligible.items() if cid == check.event_time
            ),
            start_column=columns[check.start],
            end_column=columns[check.end],
        )
    rule = SqlConstraint(
        id="",
        version="",
        term_id=draft.term_id,
        term_name=term["name"],
        parent_schema=parent.schema,
        parent_table=parent.table,
        child_schema=child.schema,
        child_table=child.table,
        parent_keys=candidate.parent_keys,
        child_keys=candidate.child_keys,
        measure=columns[draft.measure_id],
        unit=draft.unit,
        cardinality=candidate.cardinality,
        aggregations=draft.aggregations,
        population=draft.population,
        join_policy=draft.join_policy,
        issuer_column=columns.get(draft.issuer_column_id),
        issuer_value=draft.issuer_value,
        date_column=columns.get(draft.date_column_id),
        unit_column=columns.get(draft.unit_column_id),
        valid_from=draft.valid_from,
        valid_until=draft.valid_until,
        **temporal,
    )
    keys = s.catalog_key_member
    declarations = store().query_read(
        select(keys)
        .where(keys.c.table_id.in_(ev.scopes))
        .order_by(keys.c.table_id, keys.c.constraint_name, keys.c.ordinal_position)
    )
    return dict(
        draft=draft.model_dump(mode="json"),
        rule=rule.model_dump(mode="json", exclude={"id", "version"}),
        term=dict(id=draft.term_id, name=term["name"]),
        term_hash=_digest(term),
        term_tables=term["table_ids"],
        database_id=item["database_id"],
        database_name=parent.database,
        profile_id=candidate.profile_id,
        run_id=item["run_id"],
        table_ids=item["table_ids"],
        fingerprints={tid: scope.fingerprint for tid, scope in ev.scopes.items()},
        declaration_hash=_digest(declarations),
        snapshot_at=item["snapshot_at"].astimezone(timezone.utc).isoformat(),
        evidence_hash=_digest(
            [
                item["rule_version"],
                item["query_hash"],
                item["request"],
                item["observations"],
            ]
        ),
    )


def verify(ev: Evidence) -> None:
    """Re-probe the ordered keys, including unmatched rows in older discoveries."""
    if not is_flag_enabled("semantic_fk_validation_enabled"):
        raise Conflict("probes_disabled")
    query = _compile(ev.check, ev.scopes)
    cp = s.column_profile
    types = {
        r["column_id"]: r["data_type"]
        for r in store().query_read(
            select(cp.c.column_id, cp.c.data_type).where(
                cp.c.run_id == ev.candidate.profile_id, cp.c.table_id.in_(ev.scopes)
            )
        )
    }
    with (
        closing(PostgresDatabase(next(iter(ev.scopes.values())).dsn)) as db,
        db.profiling_snapshot(
            timeout_s=60, statements=5, statement_timeout_s=30
        ) as snap,
    ):
        for scope in ev.scopes.values():
            _, live = snap._table_shape(scope.schema, scope.table, scope.columns)
            if any(
                types.get(scope.eligible[col["name"]]) != col["data_type"]
                for col in live
                if col["name"] in scope.eligible
            ):
                raise Conflict("schema_changed")
        ((statement, args),) = query.statements
        obs = snap._one(sql.SQL(statement), args)[0]
        if _cardinality(ev.check, obs) != ev.candidate.cardinality:
            raise Conflict("cardinality_changed")
