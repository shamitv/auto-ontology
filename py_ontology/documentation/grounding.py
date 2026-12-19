# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Scope a definition to its physical binding and the observed population."""

from __future__ import annotations

import re
from typing import Any

Row = dict[str, Any]


def presence(profile: Row) -> str:
    """A missing observation disproves completeness. A sample cannot prove it."""
    if profile.get("withheld") or profile.get("coverage") == "skipped":
        return "unknown"
    if profile.get("nulls") or profile.get("blanks"):
        return "missing"
    if (
        profile.get("coverage") == "full"
        and profile.get("rows")
        and profile.get("nulls") == profile.get("blanks") == 0
    ):
        return "observed"
    return "unknown"


def context(facts: Row) -> Row:
    """Keep exceptions from outside this batch visible without copying values."""
    table = facts["T"]["table"]
    missing, unknown = [], []
    unreferenced, nullable = [], []
    for key, fact in facts.items():
        if key.startswith("C"):
            status = presence(fact)
            if status == "missing":
                missing.append(fact["field"])
            elif status == "unknown":
                unknown.append(fact["field"])
        elif key.startswith("L"):
            # A self-reference can exhibit both exceptions independently.
            if fact["parent"] == table and fact["parents_without_children"]:
                unreferenced.append(key)
            if fact["child"] == table and fact["null_child_keys"]:
                nullable.append(key)
    return dict(
        missing_values=missing,
        unknown_presence=unknown,
        parents_without_children=unreferenced,
        nullable_references=nullable,
    )


def _mentions(name: str, text: str) -> bool:
    """Match a whole identifier in prose, including humanized compound names."""
    words = re.findall(r"[^\W_]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name))
    if not words:
        return False
    phrase = r"[\W_]*".join(map(re.escape, words))
    return bool(re.search(rf"\b{phrase}(?:es|s)?\b", text, re.I))


_ASSERTS_PRESENT = re.compile(
    r"\b(?:each|every|all|mandatory|required|compulsory|non[- ]?null|"
    r"fully populated|no missing|no blanks?|no nulls?|without exception)\b",
    re.I,
)

# Labels are evidence for choosing a broad role, not a vocabulary for a new
# taxonomy. Keep enumerations out of generated prose, even with a valid path ID.
_LIST = re.compile(
    r"\b(?:such as|including|for example|e\.g\.|ranging from|alongside|"
    r"examples? (?:are|include)|among others)\b"
    r"|(?:\b(?:cover(?:s|ing)?|span(?:s|ning)?|(?:can )?include[sd]?|"
    r"range[sd]? from|both|mix of)\b[^.]*\b(?:to|and|or|plus)\b)"
    r"|,[^.,]+(?:,| (?:and|or|plus) )",
    re.I,
)


def category_problem(text: str, facts: Row) -> str:
    if re.search(r'["“”]|(?<!\w)[‘\x27].+?[’\x27](?!\w)', text):
        return "Omit quoted examples and describe the role in plain language"
    if any(k.startswith("D") for k in facts) and _LIST.search(text):
        return (
            "Use a single inclusive business term without listing subtypes or examples"
        )
    return ""


def population_problem(slot: str, text: str, facts: Row, scope: Row) -> str:
    """Check both ends of a relationship and the row grain, including hidden gaps."""
    field = facts[slot]
    if slot != "T" and _ASSERTS_PRESENT.search(text):
        if presence(field) != "observed":
            return "Presence is incomplete or unknown. Describe the role of a value when supplied"

    if slot == "T":
        for name in scope["missing_values"] + scope["unknown_presence"]:
            if _mentions(name, text):
                return "Define the record itself without listing optional or unverified fields"

    table = facts["T"]["table"]
    for key in scope["parents_without_children"] + scope["nullable_references"]:
        link = facts[key]
        if link["child"] == link["parent"]:
            # The table name alone says nothing about participation in a self-link.
            other = link["reference"]
        elif table == link["child"]:
            other = link["parent"]
        else:
            other = link["child"]
        if _mentions(other, text) and (slot == "T" or _ASSERTS_PRESENT.search(text)):
            return "The link excludes some records. Define the local role without requiring a match"
    return ""
