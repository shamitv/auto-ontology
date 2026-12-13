# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Check summary invariants before publishing and derive shares on readback."""

from __future__ import annotations

from decimal import Decimal, localcontext
from typing import Any

from auto_ontology.connectors.postgres_segments import GROUP_LIMIT
from auto_ontology.connectors.postgres_statistics import (
    BIN_COUNT,
    CATEGORY_LIMIT,
    GAP_LIMIT,
    PERCENTILES,
    TEXT_PATTERNS,
)


def _check(condition: bool) -> None:
    if not condition:
        raise ValueError("Inconsistent distribution")


def _count(value: int, total: int) -> bool:
    return type(value) is int and 0 <= value <= total


def validate_numeric(stats: dict[str, Any], observed: int) -> None:
    finite = stats["finite_count"]
    _check(_count(finite, observed) and stats["non_finite_count"] == observed - finite)
    for key in ("zero_count", "negative_count"):
        _check(_count(stats[key], finite))
    _check(stats["negative_count"] + stats["zero_count"] <= finite)
    if stats.get("unavailable_reason") == "mixed_or_missing_units":
        _check("sum" not in stats and "bin_counts" not in stats)
        return
    counts = stats["bin_counts"]
    _check(all(_count(n, finite) for n in counts) and sum(counts) == finite)
    ordered = ["min", *(f"p{p:02d}" for p in PERCENTILES), "max"]
    values = [stats[key] for key in ordered]
    moments = [stats[key] for key in ("sum", "mean", "variance_pop", "stddev_pop")]
    if not finite:
        _check(not counts and all(value is None for value in values + moments))
        return
    _check(all(Decimal(value).is_finite() for value in values + moments))
    quantiles = [Decimal(value) for value in values]
    _check(quantiles == sorted(quantiles))
    _check(len(counts) == (1 if quantiles[0] == quantiles[-1] else BIN_COUNT))
    _check(counts[0] > 0 and counts[-1] > 0)


def validate_statistics(row_count: int, col: dict[str, Any]) -> None:
    observed = row_count - col["null_count"]
    stats = col["statistics"]
    frequencies = stats.get("frequencies")
    distinct = col["distinct_count"]
    if distinct is not None and 0 < distinct <= CATEGORY_LIMIT:
        _check(frequencies is not None and len(frequencies) == distinct)
        _check(all(_count(n, observed) and n > 0 for n in frequencies))
        _check(
            frequencies == sorted(frequencies, reverse=True)
            and sum(frequencies) == observed
        )
    else:
        _check(frequencies is None)
    if "numeric" in stats:
        validate_numeric(stats["numeric"], observed)
        numeric = stats["numeric"]
        if tails := numeric.get("outliers"):
            if tails["unavailable_reason"]:
                _check(tails["count"] is None)
            else:
                _check(_count(tails["count"], numeric["finite_count"]))
    if "text" in stats:
        text = stats["text"]
        _check(all(_count(text[k], observed) for k in TEXT_PATTERNS))
        _check(
            sum(text[k] for k in ("uppercase", "lowercase", "mixed_case")) <= observed
        )
    if "temporal" in stats:
        time = stats["temporal"]
        _check(_count(time["finite_count"], observed))
        _check(_count(time["future_count"], time["finite_count"]))
        _check(len(time["gaps"]) == min(time["gap_count"], GAP_LIMIT))
        _check(all(g["missing_days"] > 0 for g in time["gaps"]))


def numeric_summary(stats: dict[str, Any]) -> dict[str, Any]:
    """Keep decimal strings exact even for bounds above binary64 precision."""
    result = dict(stats)
    finite = stats["finite_count"]
    result["median"] = stats.get("p50")
    result["histogram"] = []
    for name in ("negative", "zero"):
        result[name + "_percentage"] = (
            100 * stats[name + "_count"] / finite if finite else None
        )
    if stats.get("unavailable_reason"):
        return result
    bins = result.pop("bin_counts")
    if not finite:
        result["unavailable_reason"] = "no_finite_values"
        return result
    lo, hi = Decimal(stats["min"]), Decimal(stats["max"])
    with localcontext() as context:
        context.prec = max(
            28,
            max(lo.adjusted(), hi.adjusted())
            - min(lo.as_tuple().exponent, hi.as_tuple().exponent)
            + 5,
        )
        width = (hi - lo) / len(bins)
        for i, count in enumerate(bins):
            result["histogram"].append(
                dict(
                    lower=str(lo + width * i),
                    upper=str(lo + width * (i + 1)),
                    upper_inclusive=i == len(bins) - 1,
                    count=count,
                    percentage=100 * count / finite,
                )
            )
    return result


def validate_segments(total: int, segments: list[dict[str, Any]]) -> None:
    """Reconcile each requested population before its atomic table write."""
    for segment in segments:
        included = segment["included_count"]
        groups = segment["groups"]
        _check(_count(included, total))
        segment["population_count"] = total
        segment["excluded_count"] = total - included
        if segment["group_count"] > GROUP_LIMIT:
            _check(not groups and segment["unavailable_reason"] == "group_limit")
            continue
        _check(len(groups) == segment["group_count"])
        _check(sum(g["population_count"] for g in groups) == included)
        for group in groups:
            stats = group["numeric_stats"]
            observed = stats["finite_count"] + stats["non_finite_count"]
            _check(_count(observed, group["population_count"]))
            group["null_count"] = group["population_count"] - observed
            validate_numeric(stats, observed)


def summarize_segments(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare consecutive observed periods within the same anonymous group."""
    for segment in segments:
        identity = [d["key"] for d in segment["dimensions"] if d["role"] != "period"]
        previous: dict[tuple[int, ...], dict[str, Any]] = {}
        for group in segment["groups"]:
            stats = numeric_summary(group.pop("numeric_stats"))
            group["numeric"] = stats
            if "period_start" not in group:
                continue
            key = tuple(group[k] for k in identity)
            earlier = previous.get(key)
            group["previous_period_start"] = (
                earlier["period_start"] if earlier else None
            )
            group["mean_change"] = None
            if (
                earlier
                and earlier["numeric"]["mean"] is not None
                and stats["mean"] is not None
            ):
                prior, current = (
                    Decimal(earlier["numeric"]["mean"]),
                    Decimal(stats["mean"]),
                )
                with localcontext() as ctx:
                    ctx.prec = max(
                        28,
                        max(prior.adjusted(), current.adjusted())
                        - min(prior.as_tuple().exponent, current.as_tuple().exponent)
                        + 3,
                    )
                    group["mean_change"] = str(current - prior)
            previous[key] = group
    return segments


def summarize(col: dict[str, Any], observed: int) -> dict[str, Any]:
    """Statistics depend on non-NULL observations, never on inferred meanings."""
    stats = col["statistics"]
    unavailable = {
        key: "unsupported_type"
        for key in ("numeric", "text", "temporal")
        if key not in stats
    }
    result: dict[str, Any] = {"unavailable": unavailable}
    frequencies = stats.get("frequencies")
    if frequencies:
        result["category"] = dict(
            denominator=observed,
            ranked_counts=frequencies,
            percentages=[100 * n / observed for n in frequencies],
            largest_share=frequencies[0] / observed,
            below_one_percent=sum(n * 100 < observed for n in frequencies),
        )
    elif col["distinct_count"] is None:
        unavailable["category"] = "unsupported_type"
    else:
        unavailable["category"] = "category_limit" if observed else "no_non_null_values"
    if "numeric" in stats:
        result["numeric"] = numeric_summary(stats["numeric"])
    if "text" in stats:
        text = stats["text"]
        result["text"] = dict(
            text,
            percentages={
                k: 100 * text[k] / observed if observed else None for k in TEXT_PATTERNS
            },
            fixed_width_padding=stats["kind"] == "padded",
        )
        if not observed:
            unavailable["text"] = "no_non_null_values"
    if "temporal" in stats:
        time = stats["temporal"]
        result["temporal"] = dict(
            time,
            gaps_truncated=time["gap_count"] > GAP_LIMIT,
            non_finite_count=observed - time["finite_count"],
            future_percentage=100 * time["future_count"] / observed
            if observed
            else None,
        )
        if not time["finite_count"]:
            unavailable["temporal"] = "no_finite_values"
    return result
