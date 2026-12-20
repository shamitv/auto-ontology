# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Infer a subdivision from a scoped group of address field names."""

from __future__ import annotations

import re

from ._snapshot import Record, Table
from .provider import Scope

_SUBDIVISIONS = {"region", "state", "province", "county", "district", "prefecture"}
_COMPANIONS = (
    {"city", "town", "locality", "municipality"},
    {"country", "country code"},
    {"address", "street address", "postal code", "postcode", "zip code"},
)


def _label(name: str) -> str:
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", name).replace("_", " ").lower()


def _annotate_group(table: Table, names: dict[str, str], keys: set[str]) -> None:
    candidates = [name for name, label in names.items() if label in _SUBDIVISIONS]
    if len(candidates) != 1 or candidates[0] in keys:
        return
    slot = next(
        k for k, field in table.packet["slots"].items() if field == candidates[0]
    )
    fact = table.facts[slot]
    if (
        fact.get("coverage") != "full"
        or fact.get("withheld")
        or fact.get("primary_key")
        or fact.get("measure")
        or fact.get("mixed_storage")
        or not (fact.get("text_shapes") or fact.get("mixed_text_shapes"))
        or fact.get("rows", 0) <= fact.get("nulls", 0) + fact.get("blanks", 0)
    ):
        return
    companions = [
        [field for field, label in names.items() if label in group]
        for group in _COMPANIONS
    ]
    if all(companions):
        fact["address_role"] = dict(
            role="geographic subdivision", companions=[group[0] for group in companions]
        )


def annotate(data: dict[str, Table], scope: Scope) -> None:
    """Retain scoped identifiers across batch boundaries, never sibling values."""
    for ident, relation in scope.relations.items():
        table = data[ident]
        root = table.facts["T"]
        if (
            relation.kind == "view"
            or root.get("coverage") != "full"
            or root.get("failed_checks")
            or "relationship budget" in root.get("omissions", [])
        ):
            continue
        # A prefixed field could belong to another address or to an
        # operational territory. Require the same qualifier throughout.
        groups: dict[str, dict[str, str]] = {}
        for name in relation.columns:
            label = _label(name)
            if not re.fullmatch(r"[a-z]+(?: [a-z]+){0,4}", label):
                continue
            prefix, _, component = label.rpartition(" ")
            if label.endswith(
                ("postal code", "zip code", "country code", "street address")
            ):
                prefix, _, first = prefix.rpartition(" ")
                component = first + " " + component
            groups.setdefault(prefix, {})[name] = component
        keys = (
            table.keys
            | table.composite_refs
            | {k for key in relation.keys for k in key}
        )
        for names in groups.values():
            _annotate_group(table, names, keys)


def guidance(slot: str, facts: Record) -> Record | None:
    if slot.startswith("C") and facts[slot].get("address_role"):
        return dict(text="Geographic subdivision of the recorded address.", refs=[])
    return None


def problem(slot: str, text: str, facts: Record) -> str:
    """A mix of spelling formats limits format claims, not the address role."""
    if not facts[slot].get("address_role"):
        return ""
    words = set(re.findall(r"[a-z]+", text.casefold()))
    profile = facts[slot]
    # A short uppercase string need not be a code. Do not prescribe a
    # single representation when observed shapes differ.
    if (
        (profile.get("mixed_text_shapes") or len(profile.get("text_shapes", {})) > 1)
        and words & {"code", "codes", "abbreviation", "abbreviations"}
        and not words & {"or", "may", "sometimes", "some", "varies"}
    ):
        return "Describe the geographic subdivision without claiming a uniform format"
    label = _label(profile["field"]).split()[-1]
    subdivisions = words & _SUBDIVISIONS
    if not (
        (subdivisions or words & {"subdivision", "division", "area"})
        and (
            subdivisions - {label}
            or words & {"address", "geographic", "geographical", "location", "located"}
        )
    ):
        return "Explain the geographic subdivision of the recorded address without assuming a format"
    return ""
