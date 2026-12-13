# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Derive measures from observed counts without applying business meanings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MissingPopulation:
    """A numerator paired with the population that could have supplied it."""

    missing: int
    denominator: int

    def __post_init__(self) -> None:
        if not 0 <= self.missing <= self.denominator:
            raise ValueError("Missing observations must be within the population")


def missing_populations(
    fields: MissingPopulation,
    *,
    related_rows: MissingPopulation | None = None,
    expected_events: MissingPopulation | None = None,
) -> dict[str, dict[str, Any]]:
    """Phase 4 supplies independent populations after verifying a join or calendar."""
    result = {}
    for name, population, reason in (
        ("fields", fields, "empty_table"),
        ("related_rows", related_rows, "relationship_required"),
        ("expected_events", expected_events, "calendar_required"),
    ):
        result[name] = dict(
            missing_count=population.missing if population else None,
            denominator=population.denominator if population else None,
            percentage=100 * population.missing / population.denominator
            if population and population.denominator
            else None,
            unavailable_reason=reason
            if not population
            else ("empty_population" if not population.denominator else None),
        )
    return result


def _interpretations(
    counts: dict[str, Any], assertions: list[dict[str, Any]], row_count: int
) -> list[dict[str, Any]]:
    """Describe the evidence for each assertion without assigning a defect count."""
    interpretations = []
    for assertion in assertions:
        props = assertion["properties"]
        for basis in ("null", "blank", "sentinel"):
            meaning = (
                props.get("sentinel", {}).get("meaning")
                if basis == "sentinel"
                else props.get(f"{basis}_meaning")
            )
            if not meaning:
                continue
            reason = None
            if basis == "sentinel":
                key = assertion["id"]
                count = counts["sentinel_counts"].get(key)
                if key not in counts["sentinel_counts"]:
                    reason = "rescan_required"
                elif count is None:
                    reason = "variable_text_required"
            elif (
                basis == "blank"
                and counts["unavailable"].get("empty_count") == "non_text"
            ):
                count, reason = None, "non_text"
            else:
                count = counts[f"{basis}_count"]
            interpretations.append(
                dict(
                    assertion_id=assertion["id"],
                    origin=assertion["origin"],
                    source=assertion["source"],
                    revision=assertion["revision"],
                    basis=basis,
                    meaning=meaning,
                    count=count,
                    denominator=row_count,
                    unavailable_reason=reason,
                )
            )
    return interpretations


def column_measures(
    row_count: int, counts: dict[str, Any], assertions: list[dict[str, Any]]
) -> dict[str, Any]:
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
        interpretations=_interpretations(counts, assertions, row_count),
        missing_populations=missing_populations(MissingPopulation(missing, row_count)),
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
