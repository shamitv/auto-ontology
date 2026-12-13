# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Shared scope validation and public projections for Phase 4 comparisons."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import select

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling
from auto_ontology.ingestion_service.discovery import worker
from .privacy import complementary_profiles, pick, sensitive, small
from .read_models import Finding, NamedItem, Row

_RELATIONSHIPS = ("key", "relationship", "overlap")
_WITHHELD = {"withheld": True}
_COUNTERS = {
    "calendar": "expected missing measured_zero",
    "effective": "events excluded uncovered single multiple disagreements invalid_intervals overlaps gaps",
    "replay": "logical replays ambiguous_ids unreceived ambiguous_sequence out_of_order",
    "inventory": "intervals eligible unmapped gaps violations",
    "history": "population eligible excluded missing_left missing_right controls",
    "reconcile": "population eligible excluded missing_left missing_right violations shifted_periods",
    "allocation": "population eligible two_solutions impossible",
}
_CONTROLS = "targets population eligible excluded outside outside_violations informative agreement_controls violations"


class Comparison:
    """Resolve all participants, including supporting tables outside the current page."""

    def __init__(self, item: Row, scopes: dict[str, profiling._Scope]) -> None:
        self.item = item
        self.request = item["request"]
        self.kind = self.request["kind"]
        self.sides = {
            k: self.request[k]
            for k in ("left", "right", "population", "subtract", "mapping")
            if self.request.get(k)
        }
        expected = {side["table"] for side in self.sides.values()} or {
            self.request["table"]
        }
        if expected != scopes.keys():
            raise ValueError("Incomplete comparison scope")
        self.tables = [NamedItem(id=k, name=v.table) for k, v in scopes.items()]
        self.names = {
            cid: name
            for scope in scopes.values()
            for name, cid in scope.eligible.items()
        }
        self.labels: Row = {}
        for key, side in self.sides.items():
            scope = scopes[side["table"]]
            self.labels[key + "_table"] = scope.table
            self.labels[key + "_keys"] = [self.names[k] for k in side["keys"]]
            if side.get("amount"):
                self.labels[key + "_measure"] = self.names[side["amount"]]
            if side.get("unit"):
                self.labels[key + "_unit"] = side["unit"]
            if side.get("unit_column"):
                self.labels[key + "_unit_column"] = self.names[side["unit_column"]]

    def formula(self, data: Row) -> Row:
        # Allocation witnesses are individual line amounts, never a public formula.
        result = pick(data, "operation unit")
        for field in ("measure", "sequence", "date"):
            if field in data:
                result[field] = self.names[data[field]]
        return result

    def evidence(self, data: Row, admin: bool) -> Row:
        if self.kind in {"allocation", "reconcile"}:
            # Only the existence of multiple solutions is a reusable conclusion.
            return self.observations(admin)
        counts = pick(data, _CONTROLS)
        if not admin and _restricted(counts):
            return _WITHHELD
        return dict(
            **self.labels,
            **counts,
            **pick(data, "period_start signed_error absolute_error"),
        )

    def observations(self, admin: bool) -> Row:
        obs = self.item["observations"] or {}
        if not obs:
            return {}
        if self.kind == "quality":
            # The columns view supplies the same counts under column-level
            # suppression. A second copy here could bypass those restrictions.
            if not admin:
                return _WITHHELD
            return dict(
                population=obs["population"],
                columns=[
                    dict(
                        name=self.names[c["column_id"]],
                        **pick(
                            c,
                            "column_id non_null distinct possible_category candidate_key finite",
                        ),
                    )
                    for c in obs["columns"]
                ],
            )
        if self.kind == "key":
            candidates = []
            for row in obs["candidates"]:
                if not admin and (
                    sensitive(
                        row["population"],
                        row["missing"],
                        row["collisions"],
                        row["duplicate_count"],
                    )
                    or row["segmented"]
                ):
                    return _WITHHELD
                candidates.append(
                    dict(
                        members=[self.names[k] for k in row["members"]],
                        **pick(
                            row,
                            "segmented population missing collisions duplicate_count segment_count failed_segments",
                        ),
                    )
                )
            return dict(
                candidates=candidates,
                minimal=[
                    [self.names[k] for k in members] for members in obs["minimal"]
                ],
                **pick(obs, "declarations"),
            )
        if self.kind in ("relationship", "overlap"):
            result = dict(
                self.labels,
                **pick(
                    obs,
                    "declarations joined_rows agreeing_keys conflicts distinct_events unresolved",
                ),
            )
            if not admin and any(
                small(obs.get(k))
                for k in (
                    "joined_rows",
                    "agreeing_keys",
                    "conflicts",
                    "distinct_events",
                )
            ):
                return _WITHHELD
            for side in ("left", "right"):
                d = obs[side]
                counts = pick(
                    d,
                    "rows complete all_null partial orphan matched one multiple many_to_many",
                )
                if not admin and sensitive(d["rows"], *counts.values()):
                    return _WITHHELD
                result[side] = dict(counts, **pick(d, "max_matches coverage"))
                if d.get("amounts"):
                    result[side]["amounts"] = pick(
                        d["amounts"], "original joined preaggregated lost repeated"
                    )
            return result
        if self.kind == "promotion":
            groups = {
                k: pick(v, "eligible observed positive zero negative")
                for k, v in obs.items()
                if k
                in {"null", "blank", "absent", "multiple", "explicit_none", "named"}
            }
            if not admin and any(_restricted(v) for v in groups.values()):
                return _WITHHELD
            return dict(self.labels, **groups)
        if self.kind == "experiment":
            return dict(
                self.labels, **pick(obs, "state model operation operations disproof")
            )
        counters = pick(obs, _COUNTERS[self.kind])
        if not admin and _restricted(counters):
            return _WITHHELD
        result = dict(
            self.labels,
            **counters,
            **pick(
                obs,
                "agrees state limitation basket signed_error absolute_error shifted_amount",
            ),
        )
        if self.kind == "calendar" and admin:
            result.update(pick(obs, "first_missing last_missing"))
        if self.kind == "history":
            spans = obs.get("spans")
            if (
                spans
                and not admin
                and any(small(span["informative_count"]) for span in spans)
            ):
                return _WITHHELD
            result["span_count"] = obs.get("span_count")
            result["spans"] = [
                pick(
                    span,
                    "segment reading first_support last_support previous_support informative_count",
                )
                for span in spans or []
            ]
        return result


def _restricted(counts: Row) -> bool:
    """Keep dependent counts and their residuals together, including controls."""
    values = sorted({v for v in counts.values() if isinstance(v, int)})
    return any(map(small, values)) or any(
        small(b - a) for a, b in zip(values, values[1:])
    )


def comparisons(*conditions: Any, admin: bool) -> Iterator[Comparison]:
    c, r = s.discovery_comparison, s.profiling_run
    items = store().query_read(
        select(c, r.c.discovery_profile_id, r.c.database_id)
        .join(r)
        .where(*conditions)
        .order_by(r.c.requested_at.desc(), c.c.position)
    )
    hidden = set()
    if items and not admin:
        p = s.table_profile
        tables = {tid for item in items for tid in item["table_ids"]}
        attempts = store().query_read(
            select(
                p.c.run_id,
                p.c.table_id,
                p.c.status,
                p.c.fingerprint,
                p.c.row_count,
                r.c.mode,
            )
            .join(r)
            .where(p.c.table_id.in_(list(tables)), r.c.discovery_profile_id.is_(None))
            .order_by(r.c.requested_at.desc(), p.c.run_id.desc())
        )
        hidden = complementary_profiles(attempts)
    # Cache only during this read. Overlapping key and join checks for a table
    # must neither repeat the full catalog lookup nor outlive the request.
    resolved: dict[tuple[str, str], profiling._Scope] = {}
    for item in items:
        if item["rule_version"] != 1:
            continue
        pid = item["discovery_profile_id"]
        if any((tid, pid) in hidden for tid in item["table_ids"]):
            continue
        try:
            missing = [t for t in item["table_ids"] if (pid, t) not in resolved]
            if missing:
                profiles = worker._profiles(pid, missing)
                if any(
                    p["database_id"] != item["database_id"] for p in profiles.values()
                ):
                    continue
                for tid, scope in worker._resolve(profiles).items():
                    resolved[pid, tid] = scope
            scopes = {t: resolved[pid, t] for t in item["table_ids"]}
            if len({scope.dsn for scope in scopes.values()}) != 1:
                continue
            comparison = Comparison(item, scopes)
        except (profiling._Skip, ValueError, KeyError):
            # Withhold the entire comparison, including its presence in lists.
            continue
        yield comparison


def findings(
    table_id: str, profile_id: str, admin: bool, *, relationships_only: bool
) -> list[Finding]:
    c, r = s.discovery_comparison, s.profiling_run
    predicate = c.c.request["kind"].astext.in_(_RELATIONSHIPS)
    result = []
    for comparison in comparisons(
        c.c.table_ids.any(table_id),
        r.c.discovery_profile_id == profile_id,
        predicate if relationships_only else ~predicate,
        admin=admin,
    ):
        item = comparison.item
        result.append(
            Finding(
                **pick(item, "id run_id status snapshot_at failure_category"),
                profile_id=profile_id,
                kind=comparison.kind,
                tables=comparison.tables,
                observations=comparison.observations(admin),
            )
        )
    return result
