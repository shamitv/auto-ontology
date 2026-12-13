# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Version-specific, append-only decisions. Approval never publishes a definition."""

from __future__ import annotations

from typing import Literal
from sqlalchemy import select

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from .definitions import has_newer_evidence, read_definition
from .worker import _resolve, _profiles, read_findings, Row

comparison = s.discovery_comparison
hypothesis = s.discovery_hypothesis
review = s.discovery_review


def _decisions(ident: str) -> list[Row]:
    return store().query_read(
        select(review)
        .where(review.c.hypothesis_id == ident)
        .order_by(review.c.reviewed_at, review.c.id)
    )


def read_hypotheses(run_id: str) -> list[Row]:
    rows = []
    for item in read_findings(run_id):
        if item["status"] != "succeeded":
            continue
        versions = store().query_read(
            select(hypothesis)
            .where(hypothesis.c.comparison_id == item["id"])
            .order_by(hypothesis.c.id)
        )
        for version in versions:
            version.update(
                reviews=_decisions(version["id"]),
                snapshot_at=item["snapshot_at"],
                request=item["request"],
                rule_version=item["rule_version"],
                run_id=run_id,
                query_hash=item["query_hash"],
            )
            rows.append(version)
    return rows


def review_hypothesis(
    hypothesis_id: str,
    *,
    reviewer: str,
    rationale: str,
    action: Literal["approve", "reject", "request_evidence", "supersede"],
    successor_id: str | None = None,
    definition_id: str | None = None,
) -> str:
    if (
        not reviewer.strip()
        or not rationale.strip()
        or action not in {"approve", "reject", "request_evidence", "supersede"}
    ):
        raise ValueError("Expected reviewer, decision and rationale")
    if (action == "supersede") != bool(successor_id) or successor_id == hypothesis_id:
        raise ValueError("Invalid successor")
    ids = [hypothesis_id] + ([successor_id] if successor_id else [])
    with write_transaction():
        definition_hash = None
        if definition_id is not None:
            candidate = read_definition(definition_id, lock=True)
            if candidate["hypothesis_id"] != hypothesis_id or action == "supersede":
                raise ValueError("Definition does not match the review")
            if (
                action == "approve"
                and candidate["contract"]["aggregation_limit"] == "review_only"
            ):
                raise ValueError(
                    "Only a supported, scope-bound definition can be approved"
                )
            definition_hash = candidate["definition_hash"]
        run = s.profiling_run
        rows = store().query_write(
            select(
                hypothesis.c.id,
                hypothesis.c.verdict,
                comparison.c.table_ids,
                comparison.c.request,
                comparison.c.snapshot_at,
                run.c.discovery_profile_id,
            )
            .select_from(hypothesis.join(comparison).join(run))
            .where(hypothesis.c.id.in_(ids), comparison.c.status == "succeeded")
            .order_by(hypothesis.c.id)
            .with_for_update(of=hypothesis)
        )
        if len(rows) != len(ids):
            raise LookupError("Review version unavailable")
        versions = {r["id"]: r for r in rows}
        current = versions[hypothesis_id]
        for version in rows:
            _resolve(_profiles(version["discovery_profile_id"], version["table_ids"]))
        history = _decisions(hypothesis_id)
        if action == "supersede":
            successor = versions[successor_id]
            if (
                not history
                or history[-1]["action"] != "approve"
                or successor["snapshot_at"] <= current["snapshot_at"]
                or successor["request"] != current["request"]
                or [d["action"] for d in _decisions(successor_id)] != ["approve"]
            ):
                raise ValueError("A newer approved successor in this scope is required")
        elif history:
            raise ValueError("A new evidence version is required")
        if action == "approve":
            if current["verdict"] != "supported":
                raise ValueError("Only a supported version can be approved")
            if has_newer_evidence(current["request"], current["snapshot_at"]):
                raise ValueError("Newer evidence exists")
        return store().query_write(
            review.insert()
            .values(
                hypothesis_id=hypothesis_id,
                reviewer=reviewer.strip(),
                rationale=rationale.strip(),
                action=action,
                successor_id=successor_id,
                definition_id=definition_id,
                definition_hash=definition_hash,
            )
            .returning(review.c.id)
        )[0]["id"]
