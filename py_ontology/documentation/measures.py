# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Show how numeric observations are used, independently of their display names."""

from collections import defaultdict
import re

from . import roles, rules
from ._snapshot import Record, Table
from .provider import Scope


def _inventory_state(words: list[str]) -> str | None:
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


def annotate(data: dict[str, Table], scope: Scope) -> None:
    """Propagate how a view uses a value back to the exact input ID.

    Argument roles are evidence about a specific computation. A range of
    observed numbers cannot resolve a scale or the direction of a movement.
    """
    uses: dict[str, list[Record]] = defaultdict(list)
    for ident, table in data.items():
        relation = scope.relations[ident]
        for fact in table.facts.values():
            info = fact.get("lineage", {})
            if info.get("status") != "resolved":
                continue
            for rule in info.get("scales", []):
                uses[rule["input"]["column_id"]].append(
                    dict(output=relation.reference(fact["field"]), unit=rule["unit"])
                )
    for ident, table in data.items():
        relation = scope.relations[ident]
        view = table.facts["T"].get("view", {})
        for slot, field in table.packet["slots"].items():
            if slot == "T":
                continue
            fact = table.facts[slot]
            info = fact.get("lineage", {})
            sources = uses.get(relation.columns[field], [])
            words = rules._tokens(field)
            if (
                not words
                or fact.get("primary_key")
                or field in table.keys
                or fact.get("withheld")
            ):
                continue
            if not sources and (
                words[-1] in rules._IDENTIFIER | rules._UNITS
                or words[0] in {"is", "has", "can", "should"}
                or "nonnegative" not in fact
            ):
                continue
            pairs = [
                k
                for k, f in table.facts.items()
                if k.startswith("V") and f.get("measure") == field
            ]
            endpoints = set()
            for k in pairs:
                comparison = table.facts[k]
                link = table.facts[comparison["via"]]
                endpoints.add(
                    "parent record"
                    if link["parent"] == relation.label
                    else "child record"
                )
            role, unit, source, uncertainty = "value", "unknown", "inferred", ""
            if "price" in words:
                role = "price"
            elif words[-1] in {"amount", "cost", "total", "charge", "fee"}:
                role = "amount"
            elif (
                words[-1] in {"qty", "units", "quantity", "count"}
                or "units" in words
                or _inventory_state(words)
            ):
                role = "quantity"
            elif words[-1] in {
                "bytes",
                "bits",
                "seconds",
                "minutes",
                "hours",
                "milliseconds",
            }:
                role, unit = "measurement", words[-1]
            elif info.get("operation") == "count":
                role, unit, source = "count", "count", "view expression"
            elif not pairs and not sources and not info:
                continue
            if role == "quantity" and set(words) & {
                "order",
                "ordered",
                "pending",
                "reserved",
                "orders",
            }:
                uncertainty = "Confirm whether this quantity represents incoming supply or outgoing demand."
            if sources:
                scales = {r["unit"] for r in sources}
                source = "view expression"
                if len(scales) != 1:
                    role = "ambiguous"
                    uncertainty = "The calculations use this field in different roles. Confirm the scale for each use."
                else:
                    unit = next(iter(scales))
                    role = "deduction" if unit == "same unit as minuend" else "rate"
            fact["measure"] = dict(
                role=role,
                unit=unit,
                source=source,
                uncertainty=uncertainty,
                grain=view.get("grain", "record"),
                record=relation.label,
                side=next(iter(endpoints)) if len(endpoints) == 1 else "local record",
                aggregation=info.get("operation", "stored"),
                time_basis="unverified",
                comparisons=pairs,
                uses=sources[:4],
                inputs=info.get("inputs", [relation.reference(field)]),
            )


def for_model(fact: Record) -> Record:
    """Use slot identities in prompts. Keep physical IDs and paths local."""
    measure = fact.get("measure")
    if not isinstance(measure, dict):
        return fact
    return dict(
        fact,
        measure={
            k: v
            for k, v in measure.items()
            if k in ("role", "unit", "source", "uncertainty", "side", "comparisons")
            and v
        },
    )


def _phrase(name: str) -> str:
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z_ ]{1,62}", name):
        return ""
    return " ".join(rules._tokens(name))


def pending_quantity(slot: str, facts: Record) -> tuple[str, list[str]]:
    """Describe separate stored counts without deciding the direction of a flow."""
    field = facts[slot]
    if (
        field.get("measure", {}).get("role") != "quantity"
        or field.get("coverage") != "full"
        or field.get("withheld")
        or not field.get("nonnegative")
    ):
        return "", []
    qualifier = _inventory_state(_phrase(field["field"]).split())
    if not qualifier or qualifier == "on hand":
        return "", []
    for key, other in facts.items():
        if (
            key.startswith("C")
            and other.get("measure", {}).get("role") == "quantity"
            and other.get("coverage") == "full"
            and not other.get("withheld")
            and _inventory_state(_phrase(other["field"]).split()) == "on hand"
        ):
            return (
                f"Quantity {qualifier} for this item, recorded separately from stock on hand.",
                [key],
            )
    return "", []


def _price_subject(field: Record, facts: Record) -> tuple[str, list[str]]:
    """Name the related item only when a single comparison covers this record."""
    measure = field["measure"]
    comparisons = measure.get("comparisons", [])
    if measure["side"] != "child record" or len(comparisons) != 1:
        return "", []
    check = facts.get(comparisons[0], {})
    link = check.get("via")
    edge = facts.get(link, {})
    source = facts["T"]
    if (
        check.get("measure") != field["field"]
        or source.get("coverage") != "full"
        or not source.get("rows")
        or edge.get("view_link")
        or edge.get("child") != source["table"]
        or edge.get("parent") == source["table"]
        or edge.get("matched_child_rows") != source["rows"]
        or not (subject := roles._record(edge.get("parent", "")))
    ):
        return "", []
    return f" for the associated {subject}", [link]


def guidance(slot: str, facts: Record) -> Record | None:
    field = facts[slot]
    measure = field.get("measure")
    if not isinstance(measure, dict):
        return None
    label = _phrase(field["field"])
    if not label:
        return None
    refs = [slot, *measure.get("comparisons", [])]
    role = measure["role"]
    if role == "rate":
        scale = (
            "as a fraction" if measure["unit"] == "fraction" else "in percentage points"
        )
        text = (
            f"The {label} rate on this record, expressed {scale} in a view calculation."
        )
    elif role == "deduction":
        text = f"The {label} value subtracted directly from another amount in a view calculation."
    elif role == "price" and measure["side"] in {"parent record", "child record"}:
        row = roles._record(facts["T"]["table"]) or "source"
        subject, links = _price_subject(field, facts)
        text = f"{label.capitalize()} recorded on this {row} record{subject}."
        refs.extend(links)
    else:
        return None
    return dict(text=text, refs=refs)


def problem(slot: str, text: str, facts: Record) -> str:
    """Validate a model rewrite by the same evidence as the first attempt."""
    m = facts[slot].get("measure")
    if not m:
        return ""
    words = text.lower()
    if m["role"] == "rate":
        expected = (
            r"\bfraction(?:al)?\b"
            if m["unit"] == "fraction"
            else r"\bpercentage points?\b"
        )
        if not re.search(expected, words) or re.search(
            r"\b(?:currency|monetary|unknown|unclear|unspecified|not stated)\b", words
        ):
            return f"State the scale used by the view calculation ({m['unit']}) and keep it distinct from an amount"
    if m["role"] == "deduction" and re.search(
        r"\b(?:fraction|rate|percent\w*)\b", words
    ):
        return "The view subtracts this value directly. A rate is unsupported"
    if m["role"] == "price" and m["side"] in {"parent record", "child record"}:
        label = _phrase(facts[slot]["field"])
        table = _phrase(facts["T"]["table"])
        if (
            label
            and table
            and re.fullmatch(
                rf"(?:the )?{re.escape(label)} (?:(?:stored|recorded|listed) )?"
                rf"(?:in|on|from) (?:the )?{re.escape(table)} table\.?",
                words.strip(),
            )
        ):
            return "Explain the price for an individual record. Its storage location alone does not distinguish the roles"
    if m["role"] == "price" and m["side"] == "parent record":
        if re.search(
            r"\b(?:charges?|charged|paid|pays?|billed|purchased|buyer|customer|invoiced|sold)\b",
            words,
        ):
            return "Describe the local recorded price. Linked activity cannot establish an actual transaction price"
    if m["role"] == "price" and "unit" in rules._tokens(facts[slot]["field"]):
        if not re.search(r"\b(?:unit|each|one|single|individual|per)\b", words):
            return "Retain the per-unit price distinction"
    if m.get("uncertainty"):
        return (
            "Owner confirmation required. Mark the unresolved interpretation explicitly"
        )
    return ""
