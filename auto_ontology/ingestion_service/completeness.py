# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Derive measures from observed counts without applying business meanings."""

from __future__ import annotations

from typing import Any


def column_measures(row_count: int, counts: dict[str, Any]) -> dict[str, Any]:
    """Use all rows for completeness and only non-NULL values for cardinality."""
    unavailable = dict(counts["unavailable"])
    observed = row_count - counts["null_count"]
    missing = counts["null_count"] + counts["blank_count"]
    distinct = counts["distinct_count"]
    result = dict(
        counts,
        unavailable=unavailable,
        non_null_count=observed,
        missing_count=missing,
        populated_count=row_count - missing,
        repeated_count=None if distinct is None else observed - distinct,
    )
    if distinct is None:
        unavailable["repeated_count"] = unavailable["distinct_count"]

    for name in (
        "null",
        "non_null",
        "empty",
        "whitespace",
        "blank",
        "populated",
        "missing",
    ):
        count = result[f"{name}_count"]
        key = f"{name}_percentage"
        result[key] = (
            100 * count / row_count if row_count and count is not None else None
        )
        if count is None:
            unavailable[key] = unavailable[f"{name}_count"]
        elif not row_count:
            unavailable[key] = "empty_table"

    if observed and distinct is not None:
        result["distinct_ratio"] = distinct / observed
        result["distinct_percentage"] = 100 * distinct / observed
    else:
        reason = unavailable.get("distinct_count") or (
            "no_non_null_values" if row_count else "empty_table"
        )
        result["distinct_ratio"] = result["distinct_percentage"] = None
        unavailable["distinct_ratio"] = unavailable["distinct_percentage"] = reason
    return result
