# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The whole-column evidence that may cross a model boundary."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from sqlalchemy import select

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ColumnSummary:
    name: str
    missing_fraction: float
    distinct_ratio: float | None


@dataclass(frozen=True)
class ProfileSummary:
    run_id: str
    table_id: str
    snapshot_at: datetime
    columns: dict[str, ColumnSummary]

    def evidence(self, column_id: str) -> dict[str, Any]:
        """Allow-list prompt fields. IDs and names come from the caller's bindings."""
        column = self.columns[column_id]
        return dict(
            coverage="full",
            snapshot_at=self.snapshot_at.isoformat(),
            missing_fraction=column.missing_fraction,
            distinct_ratio=column.distinct_ratio,
        )


def project_summary(
    profile: dict[str, Any], scope: profiling._Scope, now: datetime
) -> ProfileSummary | None:
    """Project an already selected, successful full v3 table in its current scope.

    A stale snapshot returns None. Missing or restricted fields are omitted so
    a caller requiring a particular set of bindings can reject the whole set.
    """
    snapshot = profile["snapshot_at"].astimezone(timezone.utc)
    if not timedelta(0) <= now - snapshot < timedelta(hours=24):
        return None
    run_id, table_id = profile["run_id"], profile["table_id"]
    n = profile["row_count"]
    c = s.column_profile.c
    summary = ProfileSummary(run_id, table_id, snapshot, {})
    if scope.fingerprint != profile["fingerprint"]:
        return summary
    rows = store().query_read(
        select(c.column_id, c.null_count, c.blank_count, c.distinct_count).where(
            c.run_id == run_id, c.table_id == table_id
        )
    )
    names = {cid: name for name, cid in scope.eligible.items()}
    if {row["column_id"] for row in rows} != names.keys():
        return summary
    for row in rows:
        observed = n - row["null_count"]
        missing = row["null_count"] + row["blank_count"]
        distinct = row["distinct_count"]
        if (
            observed < 10
            or missing > n
            or (distinct is not None and distinct > observed)
        ):
            continue
        cid = row["column_id"]
        summary.columns[cid] = ColumnSummary(
            names[cid],
            missing / n,
            distinct / observed if distinct is not None else None,
        )
    return summary


def read_profile_summary(table_id: str) -> ProfileSummary | None:
    """Optional compiler evidence. Never initiate a scan or block compilation."""
    # Discovery also consumes project_summary during model proposals.
    from .profiling_jobs import settings

    p, r = s.table_profile, s.profiling_run
    try:
        if not settings()["summaries_enabled"]:
            return None
        rows = store().query_read(
            select(
                p.c.run_id,
                p.c.table_id,
                p.c.snapshot_at,
                p.c.row_count,
                p.c.fingerprint,
                r.c.database_id,
            )
            .select_from(p.join(r))
            .where(
                p.c.table_id == table_id,
                p.c.status == "succeeded",
                r.c.status.in_(("succeeded", "partial")),
                r.c.discovery_profile_id.is_(None),
                r.c.mode == "full",
                r.c.metric_version == 3,
            )
            .order_by(p.c.snapshot_at.desc(), p.c.run_id.desc())
            .limit(1)
        )
        if not rows:
            return None
        profile = rows[0]
        scope = profiling._scope(profile["database_id"], table_id, 3)
        summary = project_summary(profile, scope, datetime.now(timezone.utc))
        return summary if summary and summary.columns else None
    except profiling._Skip:
        return None
    except Exception:
        # Driver exceptions can include source credentials and row values.
        logger.warning("Profile summary unavailable for table %s", table_id)
        return None
