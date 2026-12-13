# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Catalog-only dashboard reads. Revalidate eligibility even for older snapshots."""

from __future__ import annotations

from decimal import Decimal, localcontext
from sqlalchemy import select

from auto_ontology.dal import profiling as jobs, schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling

from . import privacy
from .decisions import Conflict, evidence, hypotheses, preview, review
from .findings import findings as _findings
from .read_models import (
    Binding,
    Column,
    DefinitionPreview,
    Evidence,
    Finding,
    HistoryEntry,
    Hypothesis,
    ReviewReceipt,
    ReviewRequest,
    Row,
    Snapshot,
    TableProfile,
)

__all__ = [
    "Binding",
    "Conflict",
    "DefinitionPreview",
    "Evidence",
    "Finding",
    "HistoryEntry",
    "Hypothesis",
    "ReviewReceipt",
    "ReviewRequest",
    "TableProfile",
    "table",
    "history",
    "relationships",
    "hypotheses",
    "evidence",
    "preview",
    "review",
]


def _withhold(snap: Snapshot, reason: str) -> None:
    snap.status = "withheld"
    snap.failure_category = reason
    snap.row_count = None
    snap.duplicate_row_count = None
    snap.duplicate_unavailable_reason = None


class _Profiles:
    def __init__(self, table_id: str, admin: bool) -> None:
        t, schema = s.catalog_table, s.catalog_schema
        tables = store().query_read(
            select(t.c.name, schema.c.database_id)
            .select_from(t.join(schema))
            .where(t.c.id == table_id)
        )
        if not tables:
            raise LookupError("Table unavailable")
        self.id = table_id
        self.admin = admin
        self.name = tables[0]["name"]
        self.database_id = tables[0]["database_id"]
        self.scopes: dict[int, profiling._Scope] = {}
        self.hidden: set[tuple[str, str]] = set()
        self.unavailable: str | None = None
        try:
            self.scope(3)
        except profiling._Skip as exc:
            if str(exc) not in {
                "unsupported_source",
                "unsupported_table",
                "no_eligible_columns",
                "tags_unavailable",
                "excluded_unit",
                "ambiguous_dimension",
            }:
                raise LookupError("Table unavailable") from None
            self.unavailable = str(exc)

    def scope(self, version: int) -> profiling._Scope:
        if version not in self.scopes:
            self.scopes[version] = profiling._scope(self.database_id, self.id, version)
        return self.scopes[version]

    def attempts(self) -> list[Row]:
        if self.unavailable:
            return []
        p, r = s.table_profile, s.profiling_run
        rows = store().query_read(
            select(
                *(c for c in p.c if c.name != "segments"),
                r.c.mode,
                r.c.metric_version,
                r.c.requested_at,
            )
            .select_from(p.join(r))
            .where(
                p.c.table_id == self.id,
                r.c.database_id == self.database_id,
                r.c.discovery_profile_id.is_(None),
            )
            .order_by(r.c.requested_at.desc(), p.c.run_id.desc())
        )
        if not self.admin:
            self.hidden = privacy.complementary_profiles(rows)
        return rows

    def snapshot(self, row: Row) -> Snapshot:
        snap = Snapshot.model_validate(row)
        if snap.status == "succeeded":
            try:
                if (
                    snap.metric_version not in (1, 2, 3)
                    or self.scope(snap.metric_version).fingerprint != row["fingerprint"]
                ):
                    raise profiling._Skip("scope_changed")
            except profiling._Skip:
                _withhold(snap, "scope_changed")
            if (self.id, snap.run_id) in self.hidden:
                _withhold(snap, privacy.WITHHELD)
            if (
                not self.admin
                and snap.row_count is not None
                and privacy.sensitive(snap.row_count, snap.duplicate_row_count)
            ):
                snap.duplicate_row_count = None
                snap.duplicate_unavailable_reason = privacy.WITHHELD
        return snap

    def columns(self, snap: Snapshot) -> list[Column]:
        if snap.status != "succeeded" or snap.metric_version == 1:
            return []
        counts = jobs.column_counts(snap.run_id, self.id)
        if {c["column_id"] for c in counts} != set(
            self.scope(snap.metric_version).eligible.values()
        ):
            _withhold(snap, "scope_changed")
            return []
        return [
            privacy.column(c, snap.row_count, snap.metric_version, self.admin)
            for c in counts
        ]

    def selected(
        self, run_id: str | None
    ) -> tuple[Snapshot | None, Snapshot | None, list[Column]]:
        attempts = self.attempts()
        latest = self.snapshot(attempts[0]) if attempts else None
        if run_id is not None:
            attempts = [a for a in attempts if a["run_id"] == run_id]
            if not attempts:
                raise LookupError("Profile unavailable")
        # Full and sampled histories are independent. A failed refresh never
        # changes the displayed coverage or timestamp of an earlier success.
        for row in sorted(attempts, key=lambda a: a["mode"] != "full"):
            snap = (
                latest
                if latest and latest.run_id == row["run_id"]
                else self.snapshot(row)
            )
            columns = self.columns(snap)
            if snap.status == "succeeded":
                return snap, latest, columns
        return None, latest, []


def table(table_id: str, *, run_id: str | None = None, admin: bool) -> TableProfile:
    profiles = _Profiles(table_id, admin)
    result = TableProfile(
        table_id=table_id,
        table_name=profiles.name,
        unavailable_reason=profiles.unavailable,
    )
    if profiles.unavailable:
        return result
    chosen, result.latest_attempt, result.columns = profiles.selected(run_id)
    if not chosen:
        result.unavailable_reason = "no_profile"
        return result
    result.profile = chosen
    if chosen.metric_version == 3:
        p = s.table_profile
        segments = store().query_read(
            select(p.c.segments).where(
                p.c.table_id == table_id, p.c.run_id == chosen.run_id
            )
        )
        if segments and segments[0]["segments"]:
            result.segments = privacy.segments(
                segments[0]["segments"], result.columns, admin
            )
        if chosen.mode == "full":
            result.findings = _findings(
                table_id, chosen.run_id, admin, relationships_only=False
            )
    return result


def _delta(current: str | None, previous: str | None) -> str | None:
    if current is None or previous is None:
        return None
    with localcontext() as ctx:
        ctx.prec = len(current) + len(previous) + 2
        return str(Decimal(current) - Decimal(previous))


def _changes(
    current: Snapshot, cols: list[Column], prior: Snapshot, old: list[Column]
) -> Row:
    before = {c.column_id: c for c in old}
    changes = []
    for col in cols:
        previous = before.get(col.column_id)
        if not previous or col.withheld or previous.withheld:
            continue
        missing = None
        flagged = False
        if current.row_count and prior.row_count:
            # Compare the exact fractions before rounding the displayed change.
            numerator = 100 * (
                col.missing_count * prior.row_count
                - previous.missing_count * current.row_count
            )
            denominator = current.row_count * prior.row_count
            missing = numerator / denominator
            flagged = numerator >= 5 * denominator
        now = col.statistics.get("numeric", {})
        then = previous.statistics.get("numeric", {})
        changes.append(
            dict(
                column_id=col.column_id,
                name=col.name,
                missing_percentage_points=missing,
                median_delta=_delta(now.get("median"), then.get("median")),
                p95_delta=_delta(now.get("p95"), then.get("p95")),
                flagged=flagged,
            )
        )
    return dict(
        previous_run_id=prior.run_id,
        row_count_delta=current.row_count - prior.row_count,
        columns=changes,
    )


def history(table_id: str, *, admin: bool) -> list[HistoryEntry]:
    profiles = _Profiles(table_id, admin)
    earlier: dict[tuple[int, str], tuple[Snapshot, list[Column]]] = {}
    result = []
    for row in reversed(profiles.attempts()):
        snap = profiles.snapshot(row)
        change = None
        if snap.mode == "full" and snap.status == "succeeded":
            cols = profiles.columns(snap)
            key = (snap.metric_version, row["fingerprint"])
            if snap.status == "succeeded":
                if key in earlier:
                    change = _changes(snap, cols, *earlier[key])
                earlier[key] = (snap, cols)
        result.append(HistoryEntry(**snap.model_dump(), changes=change))
    return result[::-1]


def relationships(
    table_id: str, *, run_id: str | None = None, admin: bool
) -> list[Finding]:
    profiles = _Profiles(table_id, admin)
    snap, _, _ = profiles.selected(run_id)
    if not snap or snap.mode != "full" or snap.metric_version != 3:
        return []
    return _findings(table_id, snap.run_id, admin, relationships_only=True)
