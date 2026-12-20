# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Numerical hypotheses over checked bindings. No generated SQL or publication."""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from itertools import combinations
from math import prod
import re

from auto_ontology.semantic.cancellation import is_cancelled

from ._snapshot import Edge, Record, Table

_MAX_MEASURES = 6
_MAX_WORK = 2_000_000
_MAX_FAMILIES = 64
_TOLERANCE = Decimal("0.000001")
_IDENTIFIER = {
    "id",
    "identifier",
    "key",
    "code",
    "status",
    "category",
    "flag",
    "type",
    "index",
    "year",
    "month",
}
_UNITS = {"currency", "currencies", "denomination", "unit", "uom", "period"}
Numbers = list[Decimal | None]


def _tokens(name: str) -> list[str]:
    return re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower())


def _qualifiers(
    table: Table, candidates: dict[str, Numbers], selected: tuple[str, ...]
) -> set[str]:
    """Apply generic units to all fields and explicit measure qualifiers locally."""
    labels = {name: tuple(_tokens(name)) for name in candidates}
    qualifiers = set()
    for name in table.packet["slots"].values():
        words = _tokens(name)
        if words and words[-1] in {"code", "id"}:
            words = words[:-1]
        if not words or words[-1] not in _UNITS:
            continue
        # A quantity per unit describes contents of the unit. It is not
        # evidence that other quantities use different measurement systems.
        if words[-2:] == ["per", "unit"]:
            continue
        prefix = tuple(words[:-1])
        specific = {n for n, parts in labels.items() if parts == prefix}
        if specific and not specific.intersection(selected):
            continue
        qualifiers.add(name)
    return qualifiers


def _comparable(
    left: Table,
    right: Table,
    source: dict[str, Numbers],
    target: dict[str, Numbers],
    factors: tuple[str, ...],
    measure: str,
) -> bool:
    qualifiers = _qualifiers(left, source, factors) | _qualifiers(
        right, target, (measure,)
    )
    for name in qualifiers:
        values = set(left.columns.get(name, ()))
        if (
            len(values) != 1
            or None in values
            or values != set(right.columns.get(name, ()))
        ):
            left.omit("incompatible or variable units or periods")
            return False
    return True


def _measures(table: Table) -> dict[str, Numbers]:
    numeric = {}
    # A full scan may retain small columns for checking key alignment.
    # Their values must not re-enter the dictionary as measured comparisons.
    withheld = {
        fact["field"]
        for key, fact in table.facts.items()
        if key.startswith("C") and fact.get("withheld")
    }
    for field, values in sorted(table.columns.items()):
        words = _tokens(field)
        if (
            field in withheld
            or field in table.keys
            or words
            and words[-1] in (_IDENTIFIER | _UNITS)
        ):
            continue
        observed = [v for v in values if v is not None]
        if not observed or not all(isinstance(v, (int, float)) for v in observed):
            continue
        numeric[field] = [None if v is None else Decimal(str(v)) for v in values]
        if len(numeric) > _MAX_MEASURES:
            # Do not pick a winning formula from an arbitrary subset.
            table.omit("numeric candidate budget")
            return {}
    return numeric


def _disposition(compared: int, mismatches: int, complete: bool) -> str:
    if mismatches:
        return "contradicted"
    if not compared or not complete:
        return "insufficient"
    return "snapshot_consistent"


def _pair(edge: Edge, name: str, child: Numbers, parent: Numbers) -> Record:
    compared = matched = 0
    for value, pos in zip(child, edge.parents, strict=True):
        if pos is None or value is None or parent[pos] is None:
            continue
        compared += 1
        matched += value == parent[pos]
    complete = compared == len(child)
    return dict(
        measure=name,
        via=edge.label,
        grain=edge.binding[0],
        operator="pairwise equality",
        compared=compared,
        matched=matched,
        mismatched=compared - matched,
        excluded=len(child) - compared,
        coverage_complete=complete,
        status=_disposition(compared, compared - matched, complete),
        unit="unverified",
        intent_confirmed=False,
    )


def _test(
    groups: dict[int, list[int]],
    parent: Numbers,
    child: dict[str, Numbers],
    factors: tuple[str, ...],
    full_keys: bool,
) -> Record:
    residuals = Counter()
    inputs = [child[name] for name in factors]
    missing = 0
    for pos, rows in groups.items():
        value = parent[pos]
        if value is None or any(col[i] is None for col in inputs for i in rows):
            missing += 1
            continue
        total = sum(prod(col[i] for col in inputs) for i in rows)
        diff = total - value
        if diff == 0:
            residuals["equal"] += 1
        elif abs(diff) <= _TOLERANCE:
            residuals["within_tolerance"] += 1
        else:
            residuals["above" if diff > 0 else "below"] += 1
    compared = residuals.total()
    mismatches = residuals["above"] + residuals["below"]
    complete = full_keys and not missing
    return dict(
        factors=list(factors),
        constant_factors=[f for f in factors if len(set(child[f]) - {None}) == 1],
        compared=compared,
        matched=compared - mismatches,
        mismatched=mismatches,
        null_groups=missing,
        coverage_complete=complete,
        residuals=dict(sorted(residuals.items())),
        status=_disposition(compared, mismatches, complete),
    )


def _group(
    edge: Edge,
    groups: dict[int, list[int]],
    measure: str,
    target: Numbers,
    source: dict[str, Numbers],
    expressions: list[tuple[str, ...]],
) -> Record:
    child, fk, parent, pk = edge.binding
    full_keys = len(groups) == len(target) and not edge.population["null_child_keys"]
    alternatives = [
        _test(groups, target, source, expr, full_keys) for expr in expressions
    ]
    fits = [r for r in alternatives if r["status"] == "snapshot_consistent"]
    if not fits:
        status = (
            "insufficient"
            if any(a["status"] == "insufficient" for a in alternatives)
            else "contradicted"
        )
        next_check = (
            "Resolve missing comparisons and investigate any nonzero residuals."
        )
    elif (
        len(fits) > 1
        or fits[0]["constant_factors"]
        or len(set(target)) < 2
        or all(len(rows) == 1 for rows in groups.values())
    ):
        status = "ambiguous"
        next_check = "Compare groups with several rows and varying factors to separate the alternatives."
    else:
        status = "snapshot_consistent"
        next_check = "Verify the units and repeat on an independent period before proposing business meaning."
    return dict(
        via=edge.label,
        parent_table=parent,
        parent_key=pk,
        parent_measure=measure,
        child_table=child,
        child_key=fk,
        population=edge.population,
        operation="SUM(product of factors) grouped by child_key, compared once per parent",
        unit="unverified",
        rounding="none",
        absolute_tolerance=str(_TOLERANCE),
        alternatives=alternatives,
        status=status,
        intent_confirmed=False,
        next_check=next_check,
    )


def add_checks(data: dict[str, Table], edges: list[Edge]) -> None:
    """Test both grains, retaining failed alternatives for local review."""
    budget = _MAX_WORK
    count = 0
    measures = {name: _measures(t) for name, t in data.items()}
    for edge in edges:
        child, _, parent, _ = edge.binding
        left, right = data[child], data[parent]
        source, target = measures[child], measures[parent]
        if child == parent or not source or not target:
            continue
        expressions = [(field,) for field in source] + list(combinations(source, 2))
        budget -= (
            (len(edge.parents) + edge.population["parent_rows"])
            * len(expressions)
            * len(target)
        )
        if budget < 0 or count + len(target) > _MAX_FAMILIES:
            left.omit("comparison budget")
            continue
        for j, field in enumerate(sorted(source.keys() & target.keys())):
            if not _comparable(left, right, source, target, (field,), field):
                continue
            key = f"V{edge.label[1:]}.{j}"
            left.facts[key] = right.facts[key] = _pair(
                edge, field, source[field], target[field]
            )
        groups = defaultdict(list)
        for i, parent_pos in enumerate(edge.parents):
            if parent_pos is not None:
                groups[parent_pos].append(i)
        # SQLite stores integers and IEEE-754 doubles. Decimal from their
        # printable values with enough precision even for mixed exponents
        # avoids accidental pre-rounding of products and running totals.
        with localcontext() as ctx:
            ctx.prec = 1350
            for measure, values in target.items():
                if is_cancelled():
                    raise InterruptedError("Documentation cancelled")
                permitted = [
                    expr
                    for expr in expressions
                    if _comparable(left, right, source, target, expr, measure)
                ]
                if not permitted:
                    continue
                result = _group(edge, groups, measure, values, source, permitted)
                if len(permitted) < len(expressions):
                    result["incompatible_alternatives"] = len(expressions) - len(
                        permitted
                    )
                    if result["status"] == "snapshot_consistent":
                        result.update(
                            status="ambiguous",
                            next_check="Some alternative units or periods could not be aligned.",
                        )
                left.facts[f"R{count}"] = right.facts[f"R{count}"] = result
                count += 1
