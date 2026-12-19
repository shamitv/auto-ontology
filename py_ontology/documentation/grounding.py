# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Scope a definition to its physical binding and the observed population."""

from __future__ import annotations

from typing import Any

Row = dict[str, Any]


def presence(profile: Row) -> str:
    """A missing observation disproves completeness. A sample cannot prove it."""
    if profile.get("withheld") or profile.get("coverage") == "skipped":
        return "unknown"
    if profile.get("nulls") or profile.get("blanks"):
        return "missing"
    if (
        profile.get("coverage") == "full"
        and profile.get("rows")
        and profile.get("nulls") == profile.get("blanks") == 0
    ):
        return "observed"
    return "unknown"


def context(facts: Row) -> Row:
    """Keep exceptions from outside this batch visible without copying values."""
    table = facts["T"]["table"]
    missing, unknown = [], []
    unreferenced, nullable = [], []
    for key, fact in facts.items():
        if key.startswith("C"):
            status = presence(fact)
            if status == "missing":
                missing.append(fact["field"])
            elif status == "unknown":
                unknown.append(fact["field"])
        elif key.startswith("L"):
            # A self-reference can exhibit both exceptions independently.
            if fact["parent"] == table and fact["parents_without_children"]:
                unreferenced.append(key)
            if fact["child"] == table and fact["null_child_keys"]:
                nullable.append(key)
    return dict(
        missing_values=missing,
        unknown_presence=unknown,
        parents_without_children=unreferenced,
        nullable_references=nullable,
    )
