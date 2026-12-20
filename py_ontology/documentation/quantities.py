# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Suggest inferred measurement roles from explicit units and numeric profiles."""

from __future__ import annotations

from collections.abc import Mapping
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
_OTHER_MEASURE = re.compile(
    r"\b(?:offsets?|capacit(?:y|ies)|quotas?|throughput|rates?|limits?|per (?:second|minute|hour))\b"
)

_CONTENTS_NAME = re.compile(
    r"(?:(?:amount|count|quantity|qty|size|units|items|pieces|contents) per "
    r"(?:unit|pack|package|case|box|carton|container)|"
    r"(?:unit|pack|package|case|box|carton|container) (?:contents|size|description))"
)
_AMOUNT = re.compile(r"\s*\d+(?:[.,]\d+)?\s*(?:[a-z]+|[-×x]\s*\d)", re.I)
_SCALE = re.compile(
    r"\d\s*(?:mg|g|kg|grams?|ml|cl|l|litres?|liters?|oz|lbs?|pounds?|"
    r"pieces?|packs?|boxes|bags?|bottles?|cartons?|containers?)\b",
    re.I,
)
_COMPETING_UNIT = re.compile(
    r"[$€£¥%/]|(?:\d|\s)(?:[A-Z]{3}|cents?|dollars?|euros?|percent|seconds?|hours?)\b"
)


def annotate_contents(profile: Row, counts: Mapping[str, int]) -> None:
    """Summarize the population without emitting a value or a rare unit."""
    if (
        profile.get("coverage") == "full"
        and not profile.get("primary_key")
        and _CONTENTS_NAME.fullmatch(_words(profile.get("field", "")))
        and len(counts) > 1
        and all(_AMOUNT.match(v) and not _COMPETING_UNIT.search(v) for v in counts)
    ):
        supported = [n for value, n in counts.items() if _SCALE.search(value)]
        # Require support across rows as well as formats. A rare spelling
        # cannot outweigh most of the population, or vice versa.
        if len(supported) * 2 > len(counts) and sum(supported) * 2 > sum(
            counts.values()
        ):
            profile["quantity_format"] = "text describing counts or sizes"


class _Quantity(NamedTuple):
    role: str
    unit: str
    subject: str


def _words(name: str) -> str:
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", name).replace("_", " ").lower()


def _quantity(slot: str, facts: Row) -> _Quantity | None:
    if not slot.startswith("C"):
        return None
    profile = facts[slot]
    if (
        profile.get("coverage") != "full"
        or profile.get("withheld")
        or profile.get("primary_key")
    ):
        return None
    table = facts["T"]["table"]
    field = profile.get("field")
    if not field:
        return None
    if any(
        link.get("parent", table) == table
        and link.get("target") == field
        or link.get("child", table) == table
        and link.get("reference") == field
        for key, link in facts.items()
        if key.startswith("L")
    ):
        return None
    name = _words(field)
    if profile.get("quantity_format") and _CONTENTS_NAME.fullmatch(name):
        return _Quantity(
            "contents", "", name.split()[-1] if " per " in name else name.split()[0]
        )
    if profile.get("nonnegative") is not True:
        return None
    if match := _SIZE_NAME.fullmatch(name):
        if _OTHER_MEASURE.search(_words(table)):
            return None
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
    if quantity.role == "contents":
        text = (
            f"Description of the contents of one {quantity.subject} by count or size."
        )
    elif quantity.role == "size":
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
    if quantity.role == "contents":
        if (
            not re.search(
                r"\b(?:contents?|contains?|packed|packag\w*|count|size|how much|how many)\b",
                words,
            )
            or not re.search(rf"\b{quantity.subject}s?\b", words)
            or re.search(
                r"\b(?:count|size|weight|volume) and (?:count|size|weight|volume)\b",
                words,
            )
        ):
            return "Explain what one unit contains by count or size. Do not assume that both are supplied"
        return ""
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
        if _OTHER_MEASURE.search(words):
            return "Describe the data size without inferring a limit, position or rate"
    elif not re.search(r"\b(?:duration|elapsed|time taken|how long)\b", words):
        return "Explain the elapsed duration in the named unit"
    return ""
