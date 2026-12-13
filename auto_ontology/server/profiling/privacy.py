# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Allow-listed dashboard statistics. Suppress whole breakdowns including complements."""

from __future__ import annotations

from auto_ontology.connectors.postgres_statistics import TEXT_PATTERNS
from auto_ontology.ingestion_service.completeness import column_measures
from auto_ontology.ingestion_service.distributions import summarize, summarize_segments
from .read_models import Column, Row

MINIMUM = 10
WITHHELD = "restricted_population"


def pick(row: Row, fields: str) -> Row:
    return {k: row[k] for k in fields.split() if k in row}


def small(n: int | None) -> bool:
    return n is not None and 0 < n < MINIMUM


def sensitive(total: int, *counts: int | None) -> bool:
    """Hiding one cell is insufficient when a total and the rest are visible."""
    return small(total) or any(
        small(n) or small(total - n) for n in counts if n is not None
    )


def complementary_profiles(rows: list[Row]) -> set[tuple[str, str]]:
    """Prefer the newest full scan, then older full scans, then samples.

    Never expose two sets of totals for populations separated by 1–9 rows.
    Use the same result for history, explicit run IDs and comparisons. The
    input consists of attempts ordered from most recent to oldest.
    """
    visible: dict[tuple[str, str], set[int]] = {}
    hidden = set()
    for row in sorted(rows, key=lambda r: r["mode"] != "full"):
        if row["status"] != "succeeded":
            continue
        n = row["row_count"]
        totals = visible.setdefault((row["table_id"], row["fingerprint"]), set())
        if any(n - i in totals or n + i in totals for i in range(1, MINIMUM)):
            hidden.add((row["table_id"], row["run_id"]))
        else:
            totals.add(n)
    return hidden


def _numeric(stats: Row, admin: bool) -> Row:
    result = pick(stats, "finite_count non_finite_count unavailable_reason")
    n = stats["finite_count"]
    if not admin and (small(n) or small(stats["non_finite_count"])):
        return {"unavailable_reason": WITHHELD}
    # Keep decimal strings as measured, including interpolated percentiles.
    result.update(
        pick(stats, "mean median sum variance_pop stddev_pop p05 p25 p50 p75 p95")
    )
    if admin:
        result.update(pick(stats, "min max"))
    if admin or not sensitive(
        n,
        stats["zero_count"],
        stats["negative_count"],
        stats["zero_count"] + stats["negative_count"],
    ):
        result.update(
            pick(stats, "zero_count negative_count zero_percentage negative_percentage")
        )
    if tails := stats.get("outliers"):
        result["outliers"] = (
            pick(tails, "count unavailable_reason iqr_multiplier")
            if admin or not sensitive(n, tails["count"])
            else {"unavailable_reason": WITHHELD}
        )
    bins = stats.get("histogram", [])
    if admin or not any(small(b["count"]) for b in bins):
        result["histogram"] = [
            pick(b, "lower upper upper_inclusive count percentage") for b in bins
        ]
    else:
        result["histogram_unavailable_reason"] = WITHHELD
    return result


def _statistics(row: Row, admin: bool) -> Row:
    observed = row["non_null_count"]
    stats = summarize(row, observed)
    unavailable = dict(stats["unavailable"])
    result: Row = {"unavailable": unavailable}
    if category := stats.get("category"):
        if admin or not any(small(n) for n in category["ranked_counts"]):
            result["category"] = pick(
                category,
                "ranked_counts denominator percentages largest_share below_one_percent",
            )
        else:
            unavailable["category"] = WITHHELD
    if numeric := stats.get("numeric"):
        result["numeric"] = _numeric(numeric, admin)
    if text := stats.get("text"):
        if admin or not sensitive(observed, *(text[k] for k in TEXT_PATTERNS)):
            result["text"] = pick(
                text,
                "min_length mean_length max_length fixed_width_padding "
                + " ".join(TEXT_PATTERNS),
            )
        else:
            unavailable["text"] = WITHHELD
    if temporal := stats.get("temporal"):
        if admin or not sensitive(
            observed, temporal["finite_count"], temporal["future_count"]
        ):
            result["temporal"] = pick(
                temporal,
                "time_basis finite_count non_finite_count future_count observed_days gap_count unobserved_days",
            )
            if admin:
                result["temporal"].update(
                    pick(temporal, "earliest latest span_seconds gaps_truncated")
                )
                result["temporal"]["gaps"] = [
                    pick(g, "first_day last_day missing_days") for g in temporal["gaps"]
                ]
        else:
            unavailable["temporal"] = WITHHELD
    return result


def column(raw: Row, total: int, version: int, admin: bool) -> Column:
    base = pick(raw, "column_id name data_type")
    row = column_measures(total, raw, [])
    cells = (
        "null_count",
        "blank_count",
        "missing_count",
        "empty_count",
        "whitespace_count",
    )
    if not admin and (
        sensitive(total, *(row[k] for k in cells)) or small(row["repeated_count"])
    ):
        return Column(**base, withheld=True, unavailable={"counts": WITHHELD})
    fields = pick(
        row,
        "null_count non_null_count blank_count missing_count missing_percentage distinct_count distinct_ratio empty_count whitespace_count populated_count repeated_count",
    )
    return Column(
        **base,
        **fields,
        unavailable=row["unavailable"],
        statistics=_statistics(row, admin) if version == 3 else {},
    )


def segments(rows: list[Row], columns: list[Column], admin: bool) -> list[Row]:
    """No question refs, value labels, or adjacent-group deltas revealing suppressed cells."""
    names = {c.column_id: c.name for c in columns}
    withheld = {c.column_id for c in columns if c.withheld}
    suppressed = withheld.copy()
    if not admin:
        # A combined breakdown can reveal a hidden cell of an individual one.
        for segment in rows:
            if (
                any(d["column_id"] in withheld for d in segment["dimensions"])
                or small(segment["excluded_count"])
                or any(
                    small(g["population_count"])
                    or small(g["null_count"])
                    or small(g["numeric_stats"]["non_finite_count"])
                    or g["numeric_stats"]["finite_count"] < MINIMUM
                    for g in segment["groups"]
                )
            ):
                suppressed.add(segment["measure_id"])
    result = []
    for item in summarize_segments(rows):
        dimensions = [
            dict(name=names[d["column_id"]], role=d["role"], key=d["key"])
            for d in item["dimensions"]
        ]
        entry: Row = dict(
            measure=names[item["measure_id"]],
            dimensions=dimensions,
            groups=[],
            **pick(item, "time_basis period_grain unavailable_reason"),
        )
        result.append(entry)
        if item["measure_id"] in suppressed:
            entry["unavailable_reason"] = WITHHELD
            continue
        entry.update(
            pick(item, "population_count included_count excluded_count group_count")
        )
        fields = (
            "population_count null_count previous_period_start mean_change "
            + " ".join(d["key"] for d in dimensions)
        )
        entry["groups"] = [
            dict(**pick(g, fields), numeric=_numeric(g["numeric"], admin))
            for g in item["groups"]
        ]
    return result
