# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Scope a definition to its physical binding and the observed population."""

from __future__ import annotations

import re
from typing import Any

from py_ontology.documentation import roles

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
    scope = dict(
        missing_values=missing,
        unknown_presence=unknown,
        parents_without_children=unreferenced,
        nullable_references=nullable,
    )
    if role := _lookup_role(table, unreferenced, facts):
        scope["lookup_role"] = role
    return scope


def _lookup_role(table: str, incoming: list[str], facts: Row) -> Row | None:
    """Indirect classifications cover only part of this reference population.

    A group can describe a related item without classifying the entity
    reached through that item. State the checked use of the lookup instead.
    """
    links = [
        k
        for k, edge in facts.items()
        if k.startswith("L") and not edge.get("view_link")
    ]
    if len(links) != 1 or links[0] not in incoming:
        return None
    key = links[0]
    edge = facts[key]
    child = edge["child"]
    if (
        child == table
        or edge.get("bridge_peer")
        or not edge.get("matched_child_rows")
        or not _binding(table, child)
        or not _binding(edge["reference"], edge["target"])
    ):
        return None
    endpoint = [child, edge["reference"], table, edge["target"]]
    if not any(
        k.startswith("D")
        and f.get("path")
        and f["path"][-1] == endpoint
        and f.get("overlapping_groups")
        for k, f in facts.items()
    ):
        return None
    return dict(
        text=f"An entry in the {table} lookup that {child} records can reference.",
        link=key,
    )


def _mentions(name: str, text: str, *, at_start: bool = False) -> bool:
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


_ASSERTS_PRESENT = re.compile(
    r"\b(?:each|every|all|"
    r"fully populated|no missing|no blanks?|no nulls?|without exception)\b",
    re.I,
)

# Missingness is reported by observation() from a complete profile. A missing
# timestamp, for instance, cannot distinguish an event that never happened
# from one whose date was not recorded.
_ABSENCE = re.compile(
    r"\b(?:(?:nulls?|blanks?|empty|missing|absent|unset|unpopulated)"
    r"(?: values?)? (?:if|when|until|for|means?|indicates?|implies?|represents?|denotes?)|"
    r"(?:if|when) (?:the )?(?:value is )?(?:null|blank|missing|absent|empty)|"
    r"(?:if|when|until) (?:not|no|un\w+)|not yet)\b",
    re.I,
)
_ADDRESS_TYPE = re.compile(
    r"\b(street|residential|physical|postal|home|office|business|mailing|billing)"
    r"(?:[- ]level)?\s+address\b",
    re.I,
)


def field_problem(text: str, field: Row) -> str:
    """Keep absence semantics and unverified address subtypes out of prose."""
    if _ABSENCE.search(text):
        return "Define the value when present. Missing data cannot establish why it is absent or the state of the record"
    if field.get("temporal_precision") and re.search(
        r"\b(?:time|time[- ]?stamp|hour|minute|instant|datetime)s?\b", text, re.I
    ):
        return (
            "Describe the calendar date. The evidence does not establish a clock time"
        )
    if field.get("withheld"):
        name = re.sub(r"([a-z])([A-Z])", r"\1 \2", field.get("field", ""))
        for modifier in _ADDRESS_TYPE.findall(text):
            if not _mentions(modifier, name.replace("_", " ")):
                return "The field is restricted. Omit address subtypes absent from the identifier"
    return ""


# Labels are evidence for choosing a broad role, not a vocabulary for a new
# taxonomy. Keep enumerations out of generated prose, even with a valid path ID.
_EXAMPLE = re.compile(
    r"\be\.g\.|\b(?:such as|including|for example|ranging from|"
    r"examples? (?:are|include)|among others)\b",
    re.I,
)
_LIST = re.compile(
    r"\b(?:cover(?:s|ing)?|span(?:s|ning)?|include[sd]?|both|mix of|plus)\b"
    r"[^.;]*\b(?:and|or|plus)\b"
    r"|\w,\s+(?!whether\s+or\s+not\b)[\w-]+(?:\s+[\w-]+){0,2},?\s+(?:and|or|plus)\s+[\w-]+",
    re.I,
)


def _classified(slot: str, facts: Row, refs: set[str]) -> bool:
    """An unrelated distribution in the same batch cannot constrain a field."""
    table = facts["T"]["table"]
    field = facts[slot].get("field")
    for key, record in facts.items():
        if not key.startswith("D"):
            continue
        if slot == "T" or key in refs or record["group"] == f"{table}.{field}":
            return True
        edge = facts.get(record.get("via"), {})
        if (edge.get("child"), edge.get("reference")) == (table, field):
            return True
    return False


def _mixed_children(facts: Row) -> bool:
    """A child's categories overlap across fully covered parent records."""
    table = facts["T"]
    if table.get("coverage") != "full" or not table.get("rows"):
        return False
    for key, group in facts.items():
        if not key.startswith("D") or not group.get("overlapping_groups"):
            continue
        path = group.get("path", [])
        if len(path) != 2 or group.get("distinct_records") != table["rows"]:
            continue
        # The two links must start at the same classified record. Do not
        # transfer the interpretation through a bridge or another ancestor.
        child, reference, parent, target = path[-1]
        if parent != table["table"] or path[0][0] != child:
            continue
        if any(
            k.startswith("L")
            and not edge.get("view_link")
            and not edge.get("bridge_peer")
            and (edge["child"], edge["reference"], edge["parent"], edge["target"])
            == (child, reference, parent, target)
            for k, edge in facts.items()
        ):
            return True
    return False


def reference_guidance(slot: str, facts: Row) -> Row | None:
    """A generic identifier does not establish how the related party acted."""
    field = facts[slot]
    if slot == "T" or field.get("withheld") or not _mixed_children(facts):
        return None
    table, name = facts["T"]["table"], field.get("field")
    links = [
        (key, edge)
        for key, edge in facts.items()
        if key.startswith("L") and (edge["child"], edge["reference"]) == (table, name)
    ]
    if len(links) != 1:
        return None
    key, edge = links[0]
    parent = edge["parent"]
    if (
        parent == table
        or edge.get("view_link")
        or not name
        or not _binding(parent, name)
        or edge["target"] != name
        or not edge.get("matched_child_rows")
        or not re.fullmatch(rf"{re.escape(parent)}_?(?:id|key)", name, re.I)
    ):
        return None
    return dict(text=f"Identifier of the associated {parent} record.", refs=[key])


_CONTEXT = re.compile(
    r"\b(?:in|within|from|of) (?:the |a |an |this )?(?!(?:the|an?|this) )"
    r"([\w-]+(?: [\w-]+)?) "
    r"(?:collection|catalogue?|library|registry|inventory|database|archive)\b",
    re.I,
)


def category_problem(slot: str, text: str, facts: Row, refs: set[str]) -> str:
    if re.search(r'["“”]|(?<!\w)[‘\x27].+?[’\x27](?!\w)', text):
        return "Omit quoted examples and describe the role in plain language"
    checked = (
        roles.without_cited_classification(text, facts, refs) if slot == "T" else text
    )
    if checked is None:
        return "Cite the direct link and full distribution for each classification or omit the pair"
    if (
        _EXAMPLE.search(text)
        or _LIST.search(checked)
        and _classified(slot, facts, refs)
    ):
        return (
            "Use a single inclusive business term without listing subtypes or examples"
        )
    # A subtype can also be introduced after the noun, by qualifying
    # its collection or assigning a more specific role to a linked party.
    if slot == "T" and (context := _CONTEXT.search(text)) and _mixed_children(facts):
        table = re.sub(r"([a-z])([A-Z])", r"\1 \2", facts["T"]["table"])
        if not _mentions(context[1], table.replace("_", " ")):
            return "Describe the grouping without narrowing its domain. Linked classifications overlap"
    if hint := reference_guidance(slot, facts):
        parent = facts[hint["refs"][0]]["parent"]
        for match in re.finditer(r"\b(?:the|its|an?|this) ([\w-]+)\b", text, re.I):
            if match[1].lower() in {"associated", "linked", "referenced", "related"}:
                continue
            if _mentions(parent, text[match.end() :], at_start=True):
                return "The identifier supports an association. Omit the unverified specialization of the referenced record"
    # One adjective before a schema noun can turn a heterogeneous population
    # into a single subtype. Check the opening noun phrase, not later mentions
    # of other entities. Preserve compound table names as a whole.
    if slot == "T" and any(
        k.startswith("D")
        and (
            f.get("category_count", 0) > 1
            or len(f.get("distinct_records_by_category", ())) > 1
        )
        for k, f in facts.items()
    ):
        phrase = re.sub(r"^(?:a|an|one|the)\s+", "", text.strip(), flags=re.I)
        # Neutral record-keeping words do not narrow the observed population.
        phrase = re.sub(
            r"^(?:single|individual|catalogu?ed|recorded)\s+", "", phrase, flags=re.I
        )
        table = facts["T"]["table"]
        if not _mentions(table, " " + phrase, at_start=True):
            qualifier = re.match(r"[\w-]+", phrase)
            if qualifier and _mentions(table, phrase[qualifier.end() :], at_start=True):
                return "Drop the qualifier before the record name. The linked groups do not establish that subtype"
    return ""


_DIRECT = re.compile(
    r"\b(?:references|(?:link(?:s|ed)?|points?|joins?|refers?) (?:back )?to|"
    r"used (?:by .+? )?to (?:attach|link|join)|records use to|"
    r"(?:that|which)\s+(?:[\w-]+\s+){1,3}(?:and|or)\s+(?:[\w-]+\s+){1,3}reference(?=[.,;]|$))\b",
    re.I,
)
_CALCULATION = re.compile(
    r"\b(?:sum of|summed|adding up|multiplied by|calculated (?:by|as)|"
    r"product of .+? and)\b",
    re.I,
)
_EQUALITY = re.compile(
    r"\b(?:equals?|agrees? with|identical to|same as|matches|equal to)\b", re.I
)


def role_problem(text: str, facts: Row, refs: set[str], links: list[str]) -> str:
    """Keep the business role on the participants of a named direct link."""
    if refs.isdisjoint(links):
        return "Explain the business role and cite the supporting direct link in role_links"
    for key in links:
        edge = facts[key]
        if edge["child"] == facts["T"]["table"] and (
            label := roles.assignment_label(edge)
        ):
            if why := roles.assignment_problem(text, label):
                return why
        if edge["parent"] == facts["T"]["table"] and (
            re.search(r"\b(?:referenced|linked|joined) (?:by|from|to)\b", text, re.I)
            or re.search(
                r"\b(?:through|via|using)\s+" + re.escape(edge["reference"]) + r"\b",
                text,
                re.I,
            )
        ):
            return "Describe the function of this entity for the other record. Omit reference mechanics"
    participants = {facts[k][part] for k in links for part in ("child", "parent")}
    labels = [
        re.sub(r"([a-z])([A-Z])", r"\1 \2", label).replace("_", " ")
        for label in participants | {facts[k]["reference"] for k in links}
    ]
    others = set()
    for key, fact in facts.items():
        if key.startswith("L") and key not in links:
            if key in refs:
                return "Cite only the named role. A generic reference does not establish who acted"
            others.update((fact["child"], fact["parent"]))
        elif key.startswith("D"):
            for child, _, parent, _ in fact.get("path", []):
                others.update((child, parent))
    for other in others - participants:
        if _mentions(other, text) and not any(
            _mentions(other, label) for label in labels
        ):
            return "Explain only the named role. Omit activities and parties from other paths"
    # A second actor can also be invented without appearing anywhere in
    # the schema. Require a direct endpoint for explicit agency claims.
    for claim in re.finditer(r"\b\w+ed\s+by\b", text, re.I):
        if not any(
            _mentions(label, text[claim.end() :], at_start=True)
            for label in participants
        ):
            return "Omit the unsupported actor. Describe just the named role"
    return ""


def binding_problem(slot: str, text: str, facts: Row, refs: set[str]) -> str:
    table, field = facts["T"]["table"], facts[slot].get("field")
    for claim in _DIRECT.finditer(text):
        links = [facts[key] for key in refs if key.startswith("L")]
        # Ask for the role rather than accepting a path as proof of a direct
        # relationship. A key name may exist on either side of the same edge.
        if not any(
            (table, field) == (edge["child"], edge["reference"])
            and _mentions(edge["parent"], text[claim.end() :], at_start=True)
            for edge in links
        ):
            return "Omit join mechanics. Define the local record or field rather than a direct link"

    # A rule ID proves a measured comparison, not the operands, rounding or
    # intent of an arbitrary human-written formula. Show those in the rule view.
    if _CALCULATION.search(text):
        return "Omit the calculation. Give only the meaning of the recorded measure"
    if _EQUALITY.search(text):
        return "Omit equality claims. Verified comparisons are shown separately"
    # Even a perfect pairwise match only describes the referenced subset.
    # Do not turn a value defined on the parent into an event on the child.
    # A simple noun phrase needs no special verb. Challenge event-like
    # wording ("reached in ...") while allowing a neutral storage role.
    event = re.search(
        r"\b(?!recorded\b|listed\b|stored\b|specified\b|assigned\b|defined\b)"
        r"\w+ed\s+(?:for|at|on|to|in|by|when|during|per)\b",
        text,
        re.I,
    )
    if (
        field
        and event
        and any(
            key.startswith("V")
            and fact["measure"] == field
            and (link := facts.get(fact.get("via"), {})).get("parent") == table
            and (link.get("parents_without_children") or fact.get("mismatched"))
            for key, fact in facts.items()
        )
    ):
        return "Use the measure recorded on the parent record itself. Linked values or participation can differ"
    for key in refs:
        fact = facts[key]
        if key.startswith("V") and fact["measure"] != field:
            return "Pair comparison concerns a different measure"
        if key.startswith("R") and slot != "T":
            parent = (fact["parent_table"], fact["parent_measure"])
            factors = {
                (fact["child_table"], f)
                for entry in fact["alternatives"]
                for f in entry["factors"]
            }
            if (table, field) != parent and (table, field) not in factors:
                return "Grouped comparison concerns a different binding"
    return ""


def population_problem(slot: str, text: str, facts: Row, scope: Row) -> str:
    """Check both ends of a relationship and the row grain, including hidden gaps."""
    field = facts[slot]
    if slot != "T" and _ASSERTS_PRESENT.search(text):
        if presence(field) != "observed":
            return "Presence is incomplete or unknown. Describe the role of a value when supplied"

    if slot == "T":
        if text == scope.get("lookup_role", {}).get("text"):
            # This exact, locally derived role permits an unused entry.
            return ""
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


def _binding(table: str, field: str) -> str | None:
    # Keep arbitrary schema text, markup and delimited identifiers in the
    # evidence panel. Only render simple physical identifiers in portable text.
    if all(
        re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,63}", name) for name in (table, field)
    ):
        return f"{table}.{field}"
    return None


def observation(slot: str, facts: Row) -> tuple[str, list[str]]:
    """Return at most one reproducible qualification and its evidence IDs."""
    table = facts["T"]["table"]
    field = facts[slot].get("field")
    if slot == "T":
        for key, edge in facts.items():
            if (
                key.startswith("L")
                and edge["parent"] == table
                and (edge["parents_without_children"] or edge.get("bridge_peer"))
            ):
                source = _binding(edge["child"], edge["reference"])
                peer = edge.get("bridge_peer")
                if source and peer and _binding(peer["parent"], peer["target"]):
                    other = peer["parent"]
                    many = "multiple " if edge["max_children"] > 1 else ""
                    exceptions = (
                        " Some records have no matches through this link."
                        if edge["parents_without_children"]
                        else ""
                    )
                    return (
                        f"In this snapshot, some records link to {many}{other} records through {edge['child']}."
                        + exceptions,
                        [key],
                    )
                if source and edge["parents_without_children"]:
                    return (
                        f"Some records have no incoming reference from {source} in this snapshot.",
                        [key],
                    )
        return "", []

    profile = facts[slot]
    if profile.get("withheld") or profile.get("coverage") == "skipped":
        return "", []
    if presence(profile) == "missing" and profile.get("coverage") == "full":
        gaps = profile.get("nulls", 0) + profile.get("blanks", 0)
        if gaps == profile["rows"]:
            return "This field is empty throughout the snapshot.", [slot]
        return "Some rows in this snapshot have no value here.", [slot]

    for key, fact in facts.items():
        if (
            key.startswith("R")
            and fact["status"] == "ambiguous"
            and (fact["parent_table"], fact["parent_measure"]) == (table, field)
        ):
            return (
                "The available data does not establish how this value is calculated.",
                [key],
            )
        if (
            key.startswith("V")
            and fact["measure"] == field
            and fact["status"] == "snapshot_consistent"
            and fact["coverage_complete"]
            and fact["matched"] == fact["compared"] > 0
        ):
            via = fact["via"]
            edge = facts[via]
            other = edge["parent"] if table == edge["child"] else edge["child"]
            endpoint = _binding(other, field)
            if endpoint:
                return (
                    f"Values agree with {endpoint} on the linked rows in this snapshot.",
                    [key, via],
                )
    return "", []
