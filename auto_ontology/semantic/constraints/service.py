# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Versioned publication and access-aware resolution for semantic constraints."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import literal, select
from auto_ontology.dal.dialect import includes, json_text
from auto_ontology.dal.dialect import insert

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.dal.users import resolve_accessible_catalog_ids
from auto_ontology.ingestion_service.discovery.definitions import _digest
from .evidence import FINDINGS, comparison, contract, evidence, finding, verify
from .models import (
    ConstraintCandidate,
    Conflict,
    ConstraintDraft,
    ConstraintView,
    ConstraintPreview,
    ConstraintPublication,
    ConstraintReview,
    SqlConstraint,
)

Row = dict[str, Any]
versions, scopes = s.semantic_constraint, s.semantic_constraint_scope
db = s.catalog_database
_REVIEW = {
    "approve": "approved",
    "reject": "rejected",
    "request_evidence": "evidence_requested",
}
_PUBLICATION = {
    "stage": "staged",
    "verify": "verified",
    "activate": "active",
    "withdraw": "withdrawn",
}
_ALLOWED = {
    "stage": ("approved",),
    "verify": ("staged",),
    "activate": ("verified",),
    "withdraw": ("approved", "staged", "verified", "active", "suspended"),
}


def _lock_bindings(source_id: str, table_ids: list[str], term_id: str) -> None:
    """Order writes per database, then fence schema edits, tagging and full probes."""
    store().query_write(select(db.c.id).where(db.c.id == source_id).with_for_update())
    col, table, schema = s.catalog_column, s.catalog_table, s.catalog_schema
    store().query_write(
        select(col.c.id)
        .select_from(col.join(table).join(schema))
        .where(col.c.table_id.in_(table_ids))
        .order_by(col.c.id)
        .with_for_update()
    )
    # A PII tag takes a key-share lock on the Term. Acquire this before
    # checking eligibility, so a concurrent tag either wins or purges us.
    store().query_write(
        select(s.term.c.id).where(s.term.c.id == term_id).with_for_update()
    )


def _rule(row: Row) -> SqlConstraint:
    return SqlConstraint(
        id=row["id"], version=row["version"], **row["contract"]["rule"]
    )


def _view(row: Row, admin: bool) -> ConstraintView:
    data = row["contract"]
    rule = _rule(row)
    history = row["history"]
    rule.blocked = row["status"] in {"suspended", "withdrawn"} and any(
        e["action"] == "activate" for e in history
    )
    if not admin:
        rule.issuer_value = None
        history = [dict(at=event["at"], action=event["action"]) for event in history]
    return ConstraintView(
        id=row["id"],
        version=row["version"],
        comparison_id=row["comparison_id"],
        profile_id=data["profile_id"],
        term=data["term"],
        rule=rule,
        status=row["status"],
        reason=row["reason"],
        updated_at=row["updated_at"],
        history=history,
    )


def preview(draft: ConstraintDraft) -> ConstraintPreview:
    data = contract(draft, evidence(finding(draft.comparison_id)))
    version = _digest(data)
    return ConstraintPreview(
        version=version, rule=SqlConstraint(id="", version=version, **data["rule"])
    )


def review(body: ConstraintReview, *, actor: str) -> ConstraintView:
    if not actor.strip():
        raise ValueError("Reviewer required")
    with write_transaction():
        item = finding(body.draft.comparison_id)
        _lock_bindings(item["database_id"], item["table_ids"], body.draft.term_id)
        data = contract(body.draft, evidence(finding(item["id"], lock=True)), lock=True)
        if _digest(data) != body.version:
            raise Conflict("Preview changed")
        now = datetime.now(timezone.utc)
        rows = store().query_write(
            insert(versions)
            .values(
                comparison_id=item["id"],
                version=body.version,
                contract=data,
                status=_REVIEW[body.action],
                updated_at=now,
                history=[
                    dict(
                        action=body.action,
                        at=now.isoformat(),
                        actor=actor,
                        rationale=body.rationale,
                    )
                ],
            )
            .on_conflict_do_nothing(index_elements=[versions.c.version])
            .returning(versions)
        )
        if not rows:
            raise Conflict("Already reviewed")
        return _view(rows[0], True)


def _transition(
    row: Row,
    status: str,
    action: str,
    *,
    actor: str | None = None,
    reason: str | None = None,
) -> Row:
    now = datetime.now(timezone.utc)
    receipt = dict(action=action, at=now.isoformat(), actor=actor, rationale=reason)
    rows = store().query_write(
        versions.update()
        .where(
            versions.c.id == row["id"],
            versions.c.status == row["status"],
            versions.c.version == row["version"],
        )
        .values(
            status=status,
            updated_at=now,
            reason=reason,
            history=[*row["history"], receipt],
        )
        .returning(versions)
    )
    if not rows:
        raise Conflict("Concurrent transition")
    return rows[0]


class _WrongConnector(Exception):
    """A local client can be stale while the catalog binding remains valid."""


def _recheck(
    row: Row, *, lock: bool = False, connector: PostgresDatabase | None = None
) -> Row:
    if row["status"] not in {"approved", "staged", "verified", "active"}:
        return row
    try:
        draft = ConstraintDraft.model_validate(row["contract"]["draft"])
        ev = evidence(finding(row["comparison_id"], lock=lock))
        data = contract(draft, ev, lock=lock)
        if data != row["contract"] or _digest(data) != row["version"]:
            raise Conflict("binding_changed")
        for expected, receipt in zip(
            ("approve", "stage", "verify", "activate"), row["history"]
        ):
            if receipt["action"] != expected or not receipt["actor"]:
                raise Conflict("receipt_changed")
        if (
            len(row["history"])
            != ("approved", "staged", "verified", "active").index(row["status"]) + 1
        ):
            raise Conflict("receipt_changed")
        if connector is not None:
            try:
                matches = connector.database_name == data[
                    "database_name"
                ] and connector.matches_connection(next(iter(ev.scopes.values())).dsn)
            except Exception:
                matches = False
            if not matches:
                raise _WrongConnector
        return row
    except Conflict as exc:
        reason = str(exc)
    except (ValueError, LookupError):
        reason = "binding_unavailable"
    # Compare-and-set avoids overwriting a concurrent withdrawal or activation.
    return _transition(row, "suspended", "suspend", reason=reason)


def _disjoint(a: SqlConstraint, b: SqlConstraint) -> bool:
    return bool(
        (
            a.issuer_column
            and a.issuer_column == b.issuer_column
            and a.issuer_value != b.issuer_value
        )
        or (a.unit_column and a.unit_column == b.unit_column and a.unit != b.unit)
        or (
            a.date_column
            and a.date_column == b.date_column
            and any(
                x.valid_until and y.valid_from and x.valid_until <= y.valid_from
                for x, y in ((a, b), (b, a))
            )
        )
    )


def _reserve(row: Row, actor: str) -> None:
    data = row["contract"]
    rule = _rule(row)
    measure = _digest([rule.parent_schema, rule.parent_table, rule.measure])
    scope = _digest(
        [
            measure,
            rule.child_schema,
            rule.child_table,
            rule.issuer_column,
            rule.issuer_value,
            rule.date_column,
            str(rule.valid_from),
            str(rule.valid_until),
            rule.unit_column,
            rule.unit if rule.unit_column else None,
        ]
    )
    # The catalog database lock serializes even first activation (no scope row).
    for current in store().query_read(
        select(versions, scopes.c.scope_hash)
        .join(scopes)
        .where(
            scopes.c.database_id == data["database_id"],
            scopes.c.measure_hash == measure,
        )
        .with_for_update(of=versions)
    ):
        prior = _rule(current)
        if current["status"] == "active" and not _disjoint(rule, prior):
            if (
                (prior.child_schema, prior.child_table)
                == (rule.child_schema, rule.child_table)
                or prior.parent_keys != rule.parent_keys
                or prior.population != rule.population
                or prior.unit != rule.unit
                or set(prior.aggregations) != set(rule.aggregations)
            ):
                raise Conflict("Conflicting active constraint")
        elif current["scope_hash"] == scope:
            if (
                any(e["action"] == "suspend" for e in current["history"])
                and data["snapshot_at"] <= current["contract"]["snapshot_at"]
            ):
                raise Conflict("Newer evidence required")
            _transition(current, "superseded", "supersede", actor=actor)
    values = dict(
        constraint_id=row["id"],
        measure_id=data["draft"]["measure_id"],
        measure_hash=measure,
    )
    store().query_write(
        insert(scopes)
        .values(database_id=data["database_id"], scope_hash=scope, **values)
        .on_conflict_do_update(
            index_elements=[scopes.c.database_id, scopes.c.scope_hash], set_=values
        )
    )


def _get(body: ConstraintPublication, *, lock: bool = False) -> Row:
    stmt = select(versions).where(versions.c.id == body.id)
    rows = store().query_read(stmt.with_for_update() if lock else stmt)
    if not rows:
        raise LookupError("Constraint unavailable")
    row = rows[0]
    if row["version"] != body.version or row["status"] not in _ALLOWED[body.action]:
        raise Conflict("Invalid publication transition")
    return row


def publish(body: ConstraintPublication, *, actor: str) -> ConstraintView:
    if not actor.strip():
        raise ValueError("Publisher required")
    row = _get(body)
    data = row["contract"]
    # Keep the independent read-only source probe outside the catalog locks.
    # Re-read the exact contract and the evidence again inside the transaction.
    failure = None
    if body.action == "verify":
        try:
            verify(evidence(finding(row["comparison_id"])))
        except Conflict as exc:
            failure = str(exc)
        except Exception:
            failure = "verification_failed"
    with write_transaction():
        _lock_bindings(data["database_id"], data["table_ids"], data["term"]["id"])
        row = _get(body, lock=True)
        if body.action != "withdraw":
            row = _recheck(row, lock=True)
            if row["status"] == "suspended":
                failure = row["reason"]
            elif failure:
                _transition(row, "suspended", "suspend", reason=failure)
        if not failure:
            if body.action == "activate":
                _reserve(row, actor)
            row = _transition(row, _PUBLICATION[body.action], body.action, actor=actor)
            return _view(row, True)
    # Raise after committing the suspension.
    raise Conflict(failure)


def _allowed(data: Row, allowed: dict[str, set[str]] | None) -> bool:
    return (
        allowed is None
        or set(data["table_ids"] + data["term_tables"]) <= allowed["table_ids"]
    )


def inspect_constraints(
    table_id: str, *, zone_ids: list[str] | None, admin: bool
) -> tuple[list[ConstraintView], list[ConstraintCandidate]]:
    allowed = resolve_accessible_catalog_ids(zone_ids)
    if allowed is not None and table_id not in allowed["table_ids"]:
        return [], []
    views, candidates = [], []
    on_table = includes(literal(table_id), comparison.c.table_ids)
    for row in store().query_read(
        select(versions)
        .join(comparison)
        .where(on_table)
        .order_by(versions.c.updated_at.desc(), versions.c.id)
    ):
        if not _allowed(row["contract"], allowed):
            continue
        row = _recheck(row)
        if not admin and row["status"] != "active":
            continue
        views.append(_view(row, admin))
    if admin:
        for item in store().query_read(
            FINDINGS.where(on_table).order_by(comparison.c.snapshot_at.desc())
        ):
            if (
                allowed is not None
                and not set(item["table_ids"]) <= allowed["table_ids"]
            ):
                continue
            try:
                candidates.append(evidence(item).candidate)
            except (Conflict, ValueError, LookupError):
                continue
    return views, candidates


def _withheld(scope: Row, schema: str, table: str, measure: str) -> SqlConstraint:
    """Only the internal SQL validator may consume a withheld binding."""
    return SqlConstraint(
        id=scope["scope_hash"],
        version=scope["scope_hash"],
        parent_schema=schema,
        parent_table=table,
        measure=measure,
        blocked=True,
        child_schema="",
        child_table="",
        parent_keys=[],
        child_keys=[],
        unit="",
        cardinality="one_to_many",
        aggregations=[],
        join_policy="prohibit",
        population="all_parents",
    )


def resolve(
    database_name: str,
    *,
    zone_ids: list[str] | None,
    connector: PostgresDatabase | None = None,
) -> list[SqlConstraint]:
    """Return protected measures, independently of retrieval. Never prompt with blocked rules."""
    allowed = resolve_accessible_catalog_ids(zone_ids)
    rules = []
    withheld = []
    rows = store().query_read(
        select(scopes, versions)
        .select_from(scopes.join(db).outerjoin(versions))
        .where(
            (db.c.name == database_name)
            | (json_text(versions.c.contract, "database_name") == database_name)
        )
        .order_by(scopes.c.scope_hash)
    )
    for row in rows:
        data = row["contract"]
        if data is None:
            withheld.append(row)
            continue
        try:
            if not _allowed(data, allowed):
                raise _WrongConnector
            checked = _recheck(row, connector=connector)
            rule = _rule(checked)
            rule.blocked = checked["status"] != "active"
        except _WrongConnector:
            original = data["rule"]
            rule = _withheld(
                row,
                original["parent_schema"],
                original["parent_table"],
                original["measure"],
            )
        if rule.blocked:
            withheld.append(row)
        rules.append(rule)
    if withheld:
        # A purge leaves only an opaque id and a digest. Recover the current
        # binding solely for private SQL validation, also matching reimports.
        ns, table, column = s.catalog_schema, s.catalog_table, s.catalog_column
        query = (
            select(
                ns.c.name.label("schema"),
                table.c.name.label("relation"),
                column.c.name,
                column.c.id,
                ns.c.database_id,
            )
            .select_from(ns.join(table).join(column))
            .where(ns.c.database_id.in_({r["database_id"] for r in withheld}))
        )
        if all(row["contract"] for row in withheld):
            query = query.where(column.c.id.in_({r["measure_id"] for r in withheld}))
        by_id, by_name = {}, {}
        for col in store().query_read(query):
            target = (col["schema"], col["relation"], col["name"])
            by_id[col["id"]] = target
            by_name[col["database_id"], _digest(target)] = target
        for row in withheld:
            names = set()
            original = (row["contract"] or {}).get("rule")
            if current := by_id.get(row["measure_id"]):
                if not original or current != (
                    original["parent_schema"],
                    original["parent_table"],
                    original["measure"],
                ):
                    names.add(current)
            if not original:
                key = (row["database_id"], row["measure_hash"])
                if key in by_name:
                    names.add(by_name[key])
            rules.extend(_withheld(row, *target) for target in sorted(names))
    return rules
