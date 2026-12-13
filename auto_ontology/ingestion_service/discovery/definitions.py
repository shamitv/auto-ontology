# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Immutable, scope-bound definitions for review, independent of publication."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.utils.discovery_intents import MAX_LENGTH, clean, intent_hash
from ..profiling import _Skip
from .checks import Experiment, Reconcile, validate_check
from .worker import _profiles, _resolve, Row

definition = s.discovery_definition
comparison = s.discovery_comparison
hypothesis = s.discovery_hypothesis
review = s.discovery_review


def _digest(value: Any) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def _phrase(text: str) -> str:
    """Issuer and date qualifiers must come from the verified scope."""
    text = text.strip()
    if (
        not clean(text)
        or len(text) > MAX_LENGTH
        or not text.isprintable()
        or re.search(r"\bissuer\s+[\w.-]+|\b\d{4}-\d{2}\b", text, re.I)
    ):
        raise ValueError("Expected an unqualified, single-line business question")
    return text


def _term(term_id: str, tables: list[str], lock: bool) -> Row:
    """Bind the current semantic identity without changing the glossary."""
    t, link = s.term, s.table__term
    stmt = (
        select(
            t.c.name,
            t.c.source,
            t.c.description,
            t.c.synonyms,
            t.c.description_certified,
            t.c.name_certified,
            t.c.owner_id,
            t.c.generation_status,
            link.c.table_id,
        )
        .select_from(t.join(link))
        .where(t.c.id == term_id)
        .order_by(link.c.table_id)
    )
    rows = store().query_read(stmt.with_for_update() if lock else stmt)
    table_ids = [row.pop("table_id") for row in rows]
    if not set(table_ids).intersection(tables):
        raise ValueError("The term must represent a participating table")
    return dict(id=term_id, table_ids=table_ids, **rows[0])


def _bounds(check: Experiment, period: str | None) -> tuple[str | None, str | None]:
    """Intersect the approved half-open window with the measured UTC month."""
    start, end = check.valid_from, check.valid_until
    if check.cohort == "target_month" and period:
        month = date.fromisoformat(period)
        after = (month + timedelta(days=32)).replace(day=1)
        start, end = max(start or month, month), min(end or after, after)
        if month.day != 1 or start >= end:
            raise ValueError("Inconsistent experiment window")
    return start and start.isoformat(), end and end.isoformat()


def _contract(
    hypothesis_id: str, term_id: str, question: str, aliases: list[str], *, lock: bool
) -> tuple[Row, Row]:
    run = s.profiling_run
    stmt = (
        select(comparison, run.c.database_id, run.c.discovery_profile_id)
        .select_from(hypothesis.join(comparison).join(run))
        .where(
            hypothesis.c.id == hypothesis_id,
            comparison.c.status == "succeeded",
            run.c.status.in_(("succeeded", "partial")),
            run.c.mode == "full",
            run.c.metric_version == 3,
        )
    )
    rows = store().query_read(stmt.with_for_update(of=hypothesis) if lock else stmt)
    if not rows:
        raise LookupError("Definition evidence unavailable")
    item = rows[0]
    check = validate_check(item["request"])
    if not isinstance(check, (Experiment, Reconcile)) or item["rule_version"] != 1:
        raise ValueError("Unsupported definition version")
    profiles = _profiles(item["discovery_profile_id"], item["table_ids"])
    try:
        scopes = _resolve(profiles)
    except _Skip:
        raise ValueError("Definition scope has changed") from None
    if any(p["database_id"] != item["database_id"] for p in profiles.values()):
        raise ValueError("Definition source has changed")
    term = _term(term_id, item["table_ids"], lock)
    versions = store().query_read(
        select(hypothesis)
        .where(hypothesis.c.comparison_id == item["id"])
        .order_by(hypothesis.c.id)
    )
    version = next((v for v in versions if v["id"] == hypothesis_id), None)
    if not version:
        raise LookupError("Definition version unavailable")
    evidence, observations = version["evidence"], item["observations"]
    formula = version["formula"]
    period, issuer = evidence.get("period_start"), evidence.get("issuer_hash")
    start = end = None
    allowed = [check.right]
    eligible = False
    if isinstance(check, Experiment):
        allowed.append(check.population)
        start, end = _bounds(check, period)
        operations = observations.get("operations", [])
        # Phase 4 versions without a captured issuer and ordered controls
        # remain available to reviewers but cannot authorize a calculation.
        eligible = (
            version["verdict"] == observations["state"] == "supported"
            and observations["operation"] == formula["operation"]
            and bool(re.fullmatch("[0-9a-f]{64}", issuer or ""))
            and (check.cohort != "target_month" or period is not None)
            and len(operations) >= 2
            and sorted(operations)
            == sorted(v["formula"]["operation"] for v in versions)
        )
    elif check.subtract:
        allowed.append(check.subtract)

    def alternative(row: Row) -> Row:
        # The raw allocation witnesses and controls stay with the evidence.
        return dict(
            hypothesis_id=row["id"],
            verdict=row["verdict"],
            origin=row["origin"],
            formula={k: v for k, v in row["formula"].items() if k != "line_discounts"},
        )

    contract = dict(
        version=1,
        hypothesis_id=hypothesis_id,
        term_id=term_id,
        term_hash=_digest(term),
        question=question,
        aliases=aliases,
        database_id=item["database_id"],
        database_name=scopes[check.left.table].database,
        profile_id=item["discovery_profile_id"],
        fingerprints={tid: scope.fingerprint for tid, scope in scopes.items()},
        run_id=item["run_id"],
        comparison_id=item["id"],
        rule_version=item["rule_version"],
        query_hash=item["query_hash"],
        snapshot_at=item["snapshot_at"].astimezone(timezone.utc).isoformat(),
        evidence_hash=_digest([observations, versions]),
        request=item["request"],
        formula=alternative(version)["formula"],
        verdict=version["verdict"],
        operations=observations.get("operations", []),
        alternatives=[alternative(v) for v in versions if v["id"] != hypothesis_id],
        grain=check.left.keys,
        unit=check.left.unit,
        unit_column=check.left.unit_column,
        time_basis="UTC" if isinstance(check, Experiment) else check.time_basis,
        period_start=period,
        valid_from=start,
        valid_until=end,
        issuer_hash=issuer,
        allowed_joins=[
            dict(
                left=check.left.table,
                right=side.table,
                left_keys=check.left.keys,
                right_keys=side.keys,
            )
            for side in allowed
        ],
        aggregation_limit="ordered_updates_per_key" if eligible else "review_only",
        limitation=observations.get("limitation"),
    )
    return contract, term


def preview_definition(
    hypothesis_id: str,
    *,
    term_id: str,
    question: str,
    aliases: list[str] | None = None,
    lock: bool = False,
) -> Row:
    """Build the exact interpretation without reserving a chat intent or writing it."""
    question = _phrase(question)
    aliases = [_phrase(alias) for alias in aliases or []]
    hashes = {intent_hash(q) for q in [question, *aliases]}
    if len(aliases) > 16 or len(hashes) != len(aliases) + 1:
        raise ValueError("Expected at most 16 distinct question aliases")
    contract, _ = _contract(hypothesis_id, term_id, question, aliases, lock=lock)
    return dict(contract=contract, definition_hash=_digest(contract))


def propose_definition(
    hypothesis_id: str, *, term_id: str, question: str, aliases: list[str] | None = None
) -> str:
    """Stage one immutable interpretation for review, without publishing it."""
    with write_transaction():
        preview = preview_definition(
            hypothesis_id,
            term_id=term_id,
            question=question,
            aliases=aliases,
            lock=True,
        )
        contract, digest = preview["contract"], preview["definition_hash"]
        question = contract["question"]
        hashes = {intent_hash(q) for q in [question, *contract["aliases"]]}
        rows = store().query_write(
            insert(definition)
            .values(
                hypothesis_id=hypothesis_id,
                term_id=term_id,
                question=question,
                contract=contract,
                definition_hash=digest,
            )
            .on_conflict_do_nothing(index_elements=[definition.c.definition_hash])
            .returning(definition.c.id)
        )
        if not rows:
            rows = store().query_read(
                select(definition.c.id).where(definition.c.definition_hash == digest)
            )
        else:
            store().query_write(
                s.discovery_intent.insert().values(
                    [
                        dict(
                            definition_id=rows[0]["id"],
                            database_id=contract["database_id"],
                            intent_hash=key,
                        )
                        for key in hashes
                    ]
                )
            )
        return rows[0]["id"]


def has_newer_evidence(request: Row, snapshot: datetime) -> bool:
    return bool(
        store().query_read(
            select(comparison.c.id)
            .where(
                comparison.c.request == request,
                comparison.c.status == "succeeded",
                comparison.c.snapshot_at > snapshot,
            )
            .limit(1)
        )
    )


def read_definition(
    definition_id: str, *, approved: bool = False, lock: bool = False
) -> Row:
    """Rebuild the contract, checking source, semantic and evidence identity.

    Publication callers use lock=True inside their write transaction to
    serialize the final decision with review and supersession.
    """
    stmt = select(definition).where(definition.c.id == definition_id)
    rows = store().query_read(stmt.with_for_update() if lock else stmt)
    if not rows:
        raise LookupError("Definition unavailable")
    row = rows[0]
    contract, term = _contract(
        row["hypothesis_id"],
        row["term_id"],
        _phrase(row["question"]),
        [_phrase(alias) for alias in row["contract"]["aliases"]],
        lock=lock,
    )
    if row["contract"] != contract or row["definition_hash"] != _digest(contract):
        raise ValueError("Definition identity has changed")
    decisions = store().query_read(
        select(review).where(review.c.hypothesis_id == row["hypothesis_id"])
    )
    current = (
        len(decisions) == 1
        and decisions[0]["action"] == "approve"
        and decisions[0]["definition_id"] == definition_id
        and decisions[0]["definition_hash"] == row["definition_hash"]
        and contract["aggregation_limit"] != "review_only"
    )
    if approved and not current:
        raise ValueError("Current definition approval required")
    current_evidence = not has_newer_evidence(
        contract["request"], datetime.fromisoformat(contract["snapshot_at"])
    )
    if approved and not current_evidence:
        raise ValueError("Newer evidence exists")
    return dict(
        row,
        term=term,
        current_evidence=current_evidence,
        review_id=decisions[0]["id"] if current and current_evidence else None,
    )
