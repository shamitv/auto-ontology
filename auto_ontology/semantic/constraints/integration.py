# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Live semantic rules. Never copy a revocable constraint into a certified term."""

from __future__ import annotations

import json
import os

from sqlalchemy import select

from auto_ontology.connectors.base import SQLDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.semantic.constraints.models import SqlConstraint
from auto_ontology.server.users.postgres_dal import get_user_role


def enabled() -> bool:
    return os.getenv("ENABLE_SEMANTIC_CONSTRAINTS", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def viewer_zones() -> list[str]:
    """Viewers share enabled zones. No client-supplied zone list is trusted."""
    return [
        r["id"] for r in store().query_read(select(s.zone.c.id).where(s.zone.c.enabled))
    ]


def resolve(
    database_name: str, user_id: str | None, connector: SQLDatabase
) -> list[SqlConstraint]:
    """Refresh identity as well as reservations before every use of the rule."""
    from . import service

    role = get_user_role(user_id) if user_id else None
    zones = (
        None
        if role == s.GroupRole.ADMIN
        else viewer_zones()
        if role == s.GroupRole.VIEWER
        else []
    )
    return service.resolve(database_name, zone_ids=zones, connector=connector)


def compilation_rules(database_name: str) -> list[SqlConstraint]:
    """Revalidate the bindings of existing terms even on a zero-visit pass."""
    if not enabled():
        return []
    from . import service

    # The compiler is a catalog job. Blocked bindings remain protected, and no
    # rule text or review data is stored in the shared semantic index.
    return service.resolve(database_name, zone_ids=None)


def permitted_attribute(sql: str, rules: list[SqlConstraint]) -> bool:
    """Keep an unsafe calculation from history out of new semantic suggestions."""
    if not rules:
        return True
    import sqlglot
    from auto_ontology.retrieval.text_to_sql.react.constraint_sql import (
        validate_constraints,
    )

    try:
        statements = sqlglot.parse(sql, read="postgres")
        return (
            len(statements) == 1
            and isinstance(statements[0], sqlglot.exp.Query)
            and not validate_constraints(statements[0], rules)
        )
    except (ValueError, sqlglot.errors.SqlglotError):
        return False


def guidance(rules: list[SqlConstraint]) -> str:
    """Only reviewed, authorized fields, without comments or observed values."""
    data = [
        r.model_dump(
            mode="json",
            exclude_none=True,
            exclude={"id", "term_id", "blocked", "issuer_value"},
        )
        for r in rules
        if not r.blocked
    ]
    if not data:
        return ""
    temporal = (
        " For temporal rules use JOIN LATERAL. In the grouped detail query "
        "filter child.event_column >= parent.start_column AND "
        "(child.event_column < parent.end_column OR parent.end_column IS NULL) before grouping on the child keys."
        if any(item.get("event_column") for item in data)
        else ""
    )
    return (
        "Reviewed measure rules (JSON data). Preserve one row per parent key before "
        "aggregating the measure. For preaggregate, GROUP BY all child_keys in a "
        "separate subquery for each detail, aggregating its requested quantities. "
        "Join corresponding keys in order from the parent. Use LEFT JOIN for "
        "all_parents, INNER JOIN for matched. Never repair repetition with SUM(DISTINCT). "
        "Apply required issuer, unit and date filters on the parent first "
        "(valid_from inclusive, valid_until exclusive). Use only issuer values supplied by the caller. Do not infer missing conditions."
        + temporal
        + "\n"
        + json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    )
