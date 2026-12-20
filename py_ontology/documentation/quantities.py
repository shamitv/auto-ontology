# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Suggest inferred measurement roles from explicit units and numeric profiles."""

from __future__ import annotations

import re
from typing import Any, NamedTuple

Row = dict[str, Any]
_DATA = r"(?:kilo|mega|giga|tera)?(?:byte|bit)"
_TIME = r"(?:nano|micro|milli)?second|minute|hour"
_UNITS = re.compile(rf"\b({_DATA}|{_TIME})s?\b", re.I)
_UNCERTAIN = re.compile(
    r"\b(?:unknown|unclear|unspecified|undefined|unresolved|uncertain|unconfirmed|"
    r"not (?:stated|known|specified|clear|established|confirmed|provided)|"
    r"not (?:an? |the )?(?:data |file )?(?:size|length|duration))\b"
)

# Match the entire identifier. A unit within a rate, byte offset, quota,
# timestamp or other qualified measure does not establish size or duration.
_SIZE_NAME = re.compile(
    rf"(?:(file|payload|content|object) )?(?:(?:size|length) (?:in )?)?({_DATA})s"
)
_DURATION_NAME = re.compile(rf"(?:duration|elapsed(?: time)?) (?:in )?({_TIME})s")


class _Quantity(NamedTuple):
    role: str
    unit: str
    subject: str


def _quantity(slot: str, facts: Row) -> _Quantity | None:
    if not slot.startswith("C"):
        return None
    profile = facts[slot]
    if (
        profile.get("coverage") != "full"
        or profile.get("withheld")
        or profile.get("primary_key")
        or profile.get("nonnegative") is not True
    ):
        return None
    table = facts["T"]["table"]
    field = profile["field"]
    if any(
        (table, field)
        in ((link["parent"], link["target"]), (link["child"], link["reference"]))
        for key, link in facts.items()
        if key.startswith("L")
    ):
        return None
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", field).replace("_", " ").lower()
    if match := _SIZE_NAME.fullmatch(name):
        subject, unit = match.groups()
        if unit in {"byte", "bit"} and profile.get("integral") is not True:
            return None
        return _Quantity("size", unit, subject or "data")
    if match := _DURATION_NAME.fullmatch(name):
        return _Quantity("duration", match[1], "")
    return None


def guidance(slot: str, facts: Row) -> Row | None:
    """Offer a local interpretation without inspecting sample values."""
    quantity = _quantity(slot, facts)
    if not quantity:
        return None
    table = facts["T"]["table"]
    # A plain singular noun can make the row grain clearer. Leave other
    # physical names, including delimited identifiers, in the evidence panel.
    item = (
        table.lower() if re.fullmatch(r"[A-Z]?[a-z]{1,30}(?<!s)", table) else "record"
    )
    if quantity.role == "size":
        text = f"Size of the {quantity.subject} for this {item}, in {quantity.unit}s."
    else:
        text = f"Duration recorded for this {item}, in {quantity.unit}s."
    return dict(text=text, refs=[slot])


def problem(slot: str, text: str, facts: Row) -> str:
    """Require both the measured quantity and the unit for an inferred role."""
    quantity = _quantity(slot, facts)
    if not quantity:
        return ""
    words = text.casefold()
    units = set(_UNITS.findall(words))
    if units != {quantity.unit}:
        return f"Keep the explicit unit of {quantity.unit}s without converting it"
    if any(
        _UNCERTAIN.search(clause)
        and re.search(
            r"\b(?:size|length|duration|meaning|measures?|quantity)\b", clause
        )
        for clause in re.split(r"[.,;]", words)
    ):
        return "State the supported quantity or mark the interpretation unresolved"
    if quantity.role == "size":
        if not re.search(r"\b(?:size|length|amount of data|storage space)\b", words):
            return "Explain the data size for this item. A unit count alone omits the quantity measured"
        if re.search(
            r"\b(?:offset|capacity|quota|throughput|rate|per (?:second|minute|hour))\b",
            words,
        ):
            return "Describe the data size without inferring a limit, position or rate"
    elif not re.search(r"\b(?:duration|elapsed|time taken|how long)\b", words):
        return "Explain the elapsed duration in the named unit"
    return ""
