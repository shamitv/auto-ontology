# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Check for a replenishment pattern at a single inventory record grain."""

import re

from . import roles, rules
from ._snapshot import MIN_SUPPORT, Record, Table
from .provider import Relation, Scope


def state(words: list[str]) -> str | None:
    """Match a complete quantity label, regardless of modifier placement."""
    units = {"qty", "quantity", "units", "count"}
    if not words:
        return None
    if words[0] in units:
        state = " ".join(words[1:])
    elif words[-1] in units:
        state = " ".join(words[:-1])
    else:
        return None
    if state in {"stock", "in stock", "on hand"}:
        return "on hand"
    if state in {"pending", "reserved", "on order", "ordered"}:
        return state
    return None


def _supply_link(table: Table, scope: Scope) -> str | None:
    """Require a single declared supply role on the item, rechecked on every row."""
    root = table.facts["T"]
    links = []
    for key, edge in table.facts.items():
        if (
            not key.startswith("L")
            or edge.get("view_link")
            or edge["child"] != root["table"]
        ):
            continue
        reference = roles._noun(edge["reference"]).split()
        party = roles._record(edge["parent"])
        if party in {"buyer", "customer", "client"}:
            return None
        if party not in {"supplier", "vendor", "wholesaler"}:
            continue
        binding = (edge["child"], edge["reference"], edge["parent"], edge["target"])
        if (
            binding not in scope.declared
            or edge["parent"] == edge["child"]
            or len(reference) != 2
            or reference[0] != party
            or reference[-1] not in {"id", "key", "code", "identifier"}
            or edge["matched_child_rows"] != root["rows"]
            or edge["null_child_keys"]
            or edge["duplicate_parent_keys"]
            or edge["null_parent_keys"]
            or edge["orphan_rows"]
        ):
            return None
        links.append(key)
    return links[0] if len(links) == 1 else None


def _fields(table: Table, relation: Relation) -> dict[str, str]:
    """Match complete labels. Reject competing roles even if one was withheld."""
    found = {}
    keys = table.keys | table.composite_refs | {f for key in relation.keys for f in key}
    for slot, name in table.packet["slots"].items():
        words = roles._noun(name).split()
        role = state(words)
        if role in {"ordered", "on order"}:
            role = "ordered"
        elif re.fullmatch(
            r"(?:reorder|replenishment|restock) (?:level|point|threshold)",
            " ".join(words),
        ):
            role = "threshold"
        elif role != "on hand":
            if role or set(words) & {"backorder", "backordered", "reserved"}:
                return {}
            continue
        field = table.facts[slot]
        if (
            role in found
            or name in keys
            or field.get("coverage") != "full"
            or field.get("withheld")
            or not field.get("integral")
            or not field.get("nonnegative")
            or field.get("nulls") != 0
            or len(table.columns.get(name, ())) != table.facts["T"]["rows"]
        ):
            return {}
        found[role] = slot
    return found if len(found) == 3 else {}


def _pattern(table: Table, slots: dict[str, str]) -> Record | None:
    """Look for a contrast across shortages and sufficient stock, not a formula."""
    fields = {k: table.facts[s]["field"] for k, s in slots.items()}
    ordered, stock, level = (
        table.columns[fields[k]] for k in ("ordered", "on hand", "threshold")
    )
    below = positive = covered = sufficient = 0
    for pending, available, threshold in zip(ordered, stock, level, strict=True):
        if available < threshold:
            below += 1
            if pending:
                positive += 1
                covered += available + pending >= threshold
        elif pending:
            # A positive balance without a shortage contradicts this narrow pattern.
            return None
        elif threshold > 0:
            sufficient += 1
    # Require support on both sides of a meaningful threshold and a
    # supermajority for both associations. Allow exceptions in either direction.
    if (
        min(positive, sufficient) < MIN_SUPPORT
        or 3 * positive < 2 * below
        or 3 * covered < 2 * positive
    ):
        return None
    observation = dict(
        positive_only_below_threshold=True,
        most_shortages_have_orders=True,
        adding_ordered_quantity_usually_covers_shortfall=True,
    )
    if table.public.issuperset(fields.values()):
        observation.update(
            below_threshold=below,
            positive_orders=positive,
            shortfalls_covered=covered,
            sufficient_at_positive_threshold=sufficient,
        )
    return observation


def annotate(table: Table, relation: Relation, scope: Scope) -> None:
    """Attach only scoped evidence. Never infer a contract, receipt or ordering rule."""
    root = table.facts["T"]
    if (
        relation.kind == "view"
        or not relation.keys
        or root.get("coverage") != "full"
        or root.get("failed_checks")
        or not (slots := _fields(table, relation))
        or not (via := _supply_link(table, scope))
    ):
        return
    target = table.facts[slots["ordered"]]
    measure = target.get("measure", {})
    if measure.get("role") != "quantity" or not measure.get("uncertainty"):
        return
    # Do not combine quantities with separate unit or period qualifiers,
    # or reinterpret a measure that fits an observed transactional total.
    if rules._qualifiers(table, {}, ()) or any(
        k.startswith("R")
        and check["parent_table"] == relation.label
        and check["parent_measure"] == target["field"]
        and check["status"] in {"ambiguous", "snapshot_consistent"}
        for k, check in table.facts.items()
    ):
        return
    if pattern := _pattern(table, slots):
        target["replenishment"] = dict(
            stock=slots["on hand"], threshold=slots["threshold"], via=via, **pattern
        )
