# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Population checks shared by glossary generation and dictionary review."""

import re


def mentions(name: str, text: str, *, at_start: bool = False) -> bool:
    """Match a whole identifier in prose, including humanized compound names."""
    words = re.findall(r"[^\W_]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name))
    if not words:
        return False
    # Prose typically names one row even when a table name is plural.
    noun = words.pop().lower()
    variants = {noun, noun + "s", noun + "es"}
    if noun.endswith("s") and not noun.endswith(("ss", "us", "is")):
        variants.add(noun[:-1])
    if noun.endswith(("ches", "shes", "xes", "sses", "zes")):
        variants.add(noun[:-2])
    if noun.endswith("ies"):
        variants.add(noun[:-3] + "y")
    elif noun.endswith("y"):
        variants.add(noun[:-1] + "ies")
    last = "(?:" + "|".join(map(re.escape, sorted(variants))) + ")"
    phrase = r"[\W_]*".join([*map(re.escape, words), last])
    prefix = r"^\s+(?:(?:a|an|the|another|this)\s+)?" if at_start else ""
    return bool(re.search(rf"{prefix}\b{phrase}\b", text, re.I))


def subtype_qualifier(table: str, text: str) -> str:
    """Find a subtype adjective before an entity name, preserving compound names."""
    phrase = re.sub(r"^(?:a|an|one|the)\s+", "", text.strip(), flags=re.I)
    # Neutral record-keeping words do not narrow the observed population.
    phrase = re.sub(
        r"^(?:single|individual|catalogu?ed|recorded)\s+", "", phrase, flags=re.I
    )
    if not mentions(table, " " + phrase, at_start=True):
        qualifier = re.match(r"[\w-]+", phrase)
        if qualifier and mentions(table, phrase[qualifier.end() :], at_start=True):
            return qualifier.group().casefold()
    return ""
