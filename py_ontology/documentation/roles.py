# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Short, reviewable alternatives derived from local, checked relationships."""

from __future__ import annotations

import re
from typing import Any

Row = dict[str, Any]


def _noun(name: str) -> str:
    """Use only simple names in prose. Keep arbitrary identifiers in evidence."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z_ ]{0,62}[A-Za-z]", name):
        return ""
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", name).replace("_", " ")
    return " ".join(words.lower().split())


def _groups(table: str, rows: int, facts: Row) -> dict[str, tuple[str, str]]:
    """A distribution reached via a third table is not a local classification."""
    groups: dict[str, tuple[str, str]] = {}
    for key, distribution in facts.items():
        if not key.startswith("D") or distribution.get("row_table") != table:
            continue
        via = distribution.get("via")
        edge = facts.get(via, {})
        if (
            edge.get("view_link")
            or edge.get("child") != table
            or edge.get("parent") == table
            or edge.get("matched_child_rows") != rows
            or distribution.get("classified_rows") != rows
            or distribution.get("category_count", 0) < 2
            or not distribution.get("simple_lookup")
            # A shared property of several entities (like a region) is
            # not a name for each entity. Keep those paths as evidence.
            or distribution.get("category_count") != edge.get("parent_rows")
        ):
            continue
        label = _noun(edge["parent"])
        if label:
            groups.setdefault(label, (key, via))
    return groups


def _record(name: str) -> str:
    noun = _noun(name)
    if noun.endswith("ies") and not noun.endswith(("series", "species")):
        return noun[:-3] + "y"
    if noun.endswith(("ches", "shes", "xes", "sses", "zes")):
        return noun[:-2]
    if noun.endswith("s") and not noun.endswith(("ss", "us", "is", "ies", "news")):
        return noun[:-1]
    return noun


def _one_link(keys: list[str], facts: Row) -> str | None:
    """Prefer a declaration. An arbitrary ordering cannot resolve a tie."""
    best = [key for key in keys if facts[key].get("declared")] or keys
    return best[0] if len(best) == 1 else None


def _sparse_bridge_role(facts: Row) -> Row | None:
    """Describe the peer set only when a checked bridge is the sole link."""
    root = facts["T"]
    links = [
        (k, v) for k, v in facts.items() if k.startswith("L") and not v.get("view_link")
    ]
    if len(links) != 1 or root.get("coverage") != "full" or root.get("failed_checks"):
        return None
    key, edge = links[0]
    # The evidence collector supplies bridge_peer only for complete,
    # distinct pairs. Several matches then imply several different peers.
    peer = edge.get("bridge_peer")
    rows = root.get("rows", 0)
    if (
        not peer
        or not peer.get("target")
        or not peer.get("reference")
        or peer["reference"] == edge.get("reference")
        or edge.get("parent") != root["table"]
        or edge.get("parent_rows") != rows
        or not 0 < edge.get("parents_without_children", 0) < rows
        or not 1 < edge.get("max_children", 0) <= edge.get("child_rows", 0)
        or edge.get("matched_child_rows") != edge["child_rows"]
    ):
        return None
    record = _record(root["table"])
    other = _record(peer.get("parent", ""))
    names = {record, other, _record(edge.get("child", ""))}
    if "" in names or len(names) != 3:
        return None
    return dict(
        text=f"One {record} with a possibly empty set of associated {other} records.",
        refs=[key],
    )


def _named_reference(edge: Row) -> bool:
    """A name like ReviewedBy conveys more than an ordinary copy of a key."""
    name = _noun(edge.get("reference", ""))
    target = _noun(edge.get("target", ""))
    parent = _record(edge["parent"])
    if not (name and target and parent):
        return False
    generic = {"id", "key", "code", "identifier", "ref", "reference", "fk"}
    return bool(set(name.split()).difference(generic, target.split(), parent.split()))


def role_links(facts: Row) -> list[str]:
    """Surface a named role on a fully checked, unambiguous base record.

    The reference name is evidence for the author, never a sentence or a
    promise that a service was performed. Keep ordinary grouping, lookup,
    bridge and classification roles on their existing paths.
    """
    root = facts["T"]
    table, rows = root["table"], root.get("rows")
    if (
        root.get("coverage") != "full"
        or not rows
        or root.get("failed_checks")
        or root.get("key_pair")
        or _groups(table, rows, facts)
    ):
        return []
    incoming, outgoing = [], []
    for key, edge in facts.items():
        if not key.startswith("L") or edge.get("view_link"):
            continue
        if (
            edge.get("bridge_peer")
            or edge["parent"] == edge["child"]
            or not edge.get("child_rows")
            or edge.get("matched_child_rows") != edge["child_rows"]
        ):
            return []
        if edge["parent"] == table:
            if (
                edge.get("parent_rows") != rows
                or edge.get("parents_without_children") != 0
            ):
                return []
            incoming.append(key)
        elif edge["child"] == table:
            if edge["child_rows"] != rows:
                return []
            outgoing.append(key)
    if len(incoming) != 1 or len(outgoing) > 1:
        return []
    # An ordinary copy of the target key proves an association, but says
    # nothing about who initiated an activity on the other record.
    return [k for k in incoming + outgoing if _named_reference(facts[k])]


def assignment_label(edge: Row) -> str | None:
    """Recover a role from the local key, without inferring an action."""
    name = _noun(edge["reference"])
    label, _, suffix = name.rpartition(" ")
    if suffix not in {"id", "key", "identifier"} or not label:
        return None
    if label.split()[-1] in {"by", "to", "for", "from", "of", "via", "with"}:
        return None
    noun, parent = _record(edge["child"]), _record(edge["parent"])
    if not noun or not parent or parent == noun or label in {noun, parent}:
        return None
    return label


def assignment_problem(text: str, label: str) -> str:
    """Check explicit role claims without guessing that different jobs are synonyms."""
    match = re.search(
        r"\b(?:an? assigned|assigned an?)\s+([a-z]+(?:[ -][a-z]+)*)", text, re.I
    )
    if not match:
        return ""
    stated = re.findall(r"[a-z]+", match[1].casefold())
    expected = label.split()
    # Allow a shortened key token to be spelled out in prose. Require
    # every qualifier in order so a shared last word cannot hide a swap.
    if len(stated) >= len(expected) and all(
        word == token or (len(token) >= 3 and word.startswith(token))
        for token, word in zip(expected, stated)
    ):
        return ""
    return "The assignment does not match the role named by the checked reference."


def row_alternative(facts: Row, scope: Row) -> Row | None:
    """Shorten a disputed table draft using only checked direct bindings."""
    if (role := scope.get("lookup_role")) and not facts[role["link"]].get("view_link"):
        return dict(text=role["text"], refs=[role["link"]])
    root = facts["T"]
    table, rows = root["table"], root.get("rows")
    noun = _record(table)
    if not noun or not rows or root.get("coverage") != "full":
        return None
    if named := role_links(facts):
        # Only the referencing record assigns a role. A name on an
        # incoming edge does not establish what the target did.
        if len(named) == 1 and facts[named[0]]["child"] == table:
            if label := assignment_label(facts[named[0]]):
                return dict(text=f"One {noun} with an assigned {label}.", refs=named)
        return None
    parents = {
        key: _record(edge["parent"])
        for key, edge in facts.items()
        if key.startswith("L")
        and not edge.get("view_link")
        and edge["child"] == table != edge["parent"]
        and edge.get("matched_child_rows") == rows
        and _record(edge["parent"])
    }
    pair = root.get("key_pair")
    if pair:
        keys = pair["via"]
        if (
            pair["complete_rows"] != rows
            or len(keys) != 2
            or len({parents.get(k) for k in keys if k in parents}) != 2
        ):
            return None
        left, right = (parents[k] for k in keys)
        if pair["distinct_pairs"] != rows:
            # Many records can have the same parents. Both references
            # still describe the record, but the pair cannot identify it.
            if not pair["other_fields"]:
                return None
            return dict(
                text=f"One {noun} associated with one {left} and one {right}.",
                refs=keys,
            )
        subject = f"{noun} record" if pair["other_fields"] else "association"
        return dict(
            text=f"One {subject} pairing one {left} with one {right}.",
            refs=keys,
        )
    # A parent record can organize a group of children, even though this
    # alone establishes neither the purpose nor exclusivity of that group.
    children = [
        key
        for key, edge in facts.items()
        if key.startswith("L")
        and not edge.get("view_link")
        and edge["parent"] == table != edge["child"]
        and edge.get("parent_rows") == rows
        and edge.get("parents_without_children") == 0
        and edge.get("max_children", 0) > 1
        and _record(edge["child"])
    ]
    if key := _one_link(children, facts):
        edge = facts[key]
        child = _record(edge["child"])
        for label, group in facts.items():
            if (
                label.startswith("D")
                and group.get("via") == key
                and group.get("simple_lookup")
                and group.get("category_count") == rows
                and group.get("classified_rows") == edge.get("child_rows")
            ):
                return dict(
                    text=f"One {noun} category used to classify {child} records.",
                    refs=[key, label],
                )
        return dict(text=f"One {noun} grouping related {child} records.", refs=[key])
    if key := _one_link(list(parents), facts):
        return dict(
            text=f"One {noun} associated with one {parents[key]} record.", refs=[key]
        )
    return _sparse_bridge_role(facts)


_ROW_WORDS = frozenset(
    "a an the each per one single individual this in of for is as to table row "
    "entry record item database system catalog catalogue represents representing "
    "represented describes describing stores storing stored recorded".split()
)


def restates_label(text: str, facts: Row, scope: Row) -> bool:
    """Fail a bare catalog label only when a supported role is available."""
    noun = _record(facts["T"]["table"])
    if not noun:
        return False
    # Repeating the grain in a second clause adds no meaning. Keep any
    # additional business qualifier for independent review.
    words = set(re.findall(r"[^\W_]+", text.casefold()))
    subject = set(noun.split())
    if links := role_links(facts):
        # Naming both ends of a link still leaves its purpose unexplained.
        generic = set(
            "groups grouping grouped related records linked associated with".split()
        )
        for key in links:
            for name in (facts[key]["child"], facts[key]["parent"]):
                generic.update(_noun(name).split())
                generic.update(_record(name).split())
        return subject <= words and not words.difference(generic, _ROW_WORDS)
    if subject <= words and not words.difference(subject, _ROW_WORDS):
        return bool(row_alternative(facts, scope))
    match = re.fullmatch(
        rf"(?:(?:a|an|one|the) )?{re.escape(noun)}(?: (?:entry|record|item))?"
        r"(?: in (?:this |the )?(?:catalog(?:ue)?|database|system|table))?"
        r",? (?:(?:serving|acting) as )?(?:one|an?) endpoint"
        r"(?: (?:of|in) (?:[\w-]+ ){0,5}(?:association|relationship|link))?\.?",
        text.strip(),
        re.I,
    )
    return bool(match and _sparse_bridge_role(facts))


def field_alternative(field: Row, table: str) -> Row | None:
    """Recover only the role the identifier supplies, without seeing values."""
    if field.get("withheld") != "restricted field" or field.get("primary_key"):
        return None
    record, name = _record(table), _noun(field.get("field", ""))
    if not record:
        return None
    if name == "address":
        return dict(text=f"Address associated with this {record}.", refs=[])
    if name.endswith(" address") and field.get("delivery_context"):
        return dict(text=f"Delivery address for this {record}.", refs=[])
    if name.endswith(" name") and name != record + " name":
        return dict(text=f"{name.capitalize()} recorded for this {record}.", refs=[])
    return None


_RECORD_WORDS = frozenset(
    "a an the of for its this as is in on with from here name named associated "
    "recorded stored supplied given listed attached record row entry table field "
    "database value column".split()
)


def loses_name_role(text: str, table: str, field: str) -> bool:
    """A record's name alone cannot explain whose qualified name it holds."""
    record, name = _record(table), _noun(field)
    if not record or not name.endswith(" name") or name == record + " name":
        return False
    # Check the substance of the definition rather than matching one sentence
    # template. A paraphrase can identify the role without a literal match.
    words = set(re.findall(r"[^\W_]+", re.sub(r"['’]s\b", "", text.casefold())))
    if "name" not in words:
        return False
    qualifiers = set(name.split()[:-1]) - set(record.split())
    if words & qualifiers:
        return False
    return not words.difference(_RECORD_WORDS, record.split(), _noun(table).split())


def without_cited_classification(text: str, facts: Row, refs: set[str]) -> str | None:
    """Separate a cited classification clause, returning None for unsupported pairs."""
    match = re.search(r",\s+classified by ([a-z ]+) and ([a-z ]+)\.?$", text, re.I)
    if not match:
        return text
    source = facts["T"]
    if source.get("coverage") != "full" or not source.get("rows"):
        return None
    groups = _groups(source["table"], source["rows"], facts)
    names = {name.lower() for name in match.groups()}
    if len(names) == 2 and all(
        name in groups and set(groups[name]) <= refs for name in names
    ):
        return text[: match.start()]
    return None


def _classification(table: str, rows: int, facts: Row) -> Row | None:
    groups = list(_groups(table, rows, facts).items())[:2]
    if not groups:
        return None
    refs = [key for _, pair in groups for key in pair]
    subject = f"One {_record(table)} record"
    # A price on an independently listed item can be distinguished from
    # one recorded on a related occurrence. Require a verified comparison,
    # and direct support on this slot, before including that role.
    for key, column in facts.items():
        measure = column.get("measure", {})
        if (
            key.startswith("C")
            and measure.get("role") == "price"
            and measure.get("side") == "parent record"
            and (price := _noun(column["field"]))
            and column.get("coverage") == "full"
            and not column.get("withheld")
            and column.get("nulls") == column.get("blanks") == 0
            and any(
                facts.get(facts[ref]["via"], {}).get("parents_without_children")
                for ref in measure.get("comparisons", [])
                if ref in facts
            )
        ):
            subject = f"One {_record(table)} listed with its {price},"
            refs.append(key)
            break
    return dict(
        text=f"{subject} classified by {' and '.join(name for name, _ in groups)}.",
        refs=refs,
    )


def guidance(slot: str, facts: Row) -> Row | None:
    """Derive a candidate only when its role is supported at this row grain."""
    source = facts["T"]
    table = source["table"]
    noun = _noun(table)
    rows = source.get("rows")
    if not noun or not rows or source.get("coverage") != "full":
        return None
    links = {k: v for k, v in facts.items() if k.startswith("L")}
    if slot == "T":
        # A pair of references can represent an association. Do not replace
        # its meaning with just one endpoint or an unrelated classification.
        if source.get("key_pair") and not source["key_pair"]["other_fields"]:
            return None
        for key, edge in links.items():
            if (
                edge["parent"] == edge["child"] == table
                and 0 < edge.get("matched_child_rows", 0) < rows
                and edge.get("null_child_keys", 0) > 0
            ):
                return dict(
                    text=f"One {noun} record that can be associated with a record of the same kind.",
                    refs=[key],
                )
        classification = _classification(table, rows, facts)
        if classification:
            return classification
        # A filtered or aggregated view can match a parent as neatly as
        # its source. Give the author the checked base role from the start.
        if any(
            e.get("view_link") and e["parent"] == table for e in links.values()
        ) and not _sparse_bridge_role(facts):
            return row_alternative(facts, {})
        return None

    field = facts[slot]
    if (
        field.get("withheld")
        or field.get("coverage") != "full"
        or field.get("distinct") != rows
        or field.get("rows") != rows
        or field.get("blanks") != 0
        or field.get("nulls") != 0
    ):
        return None
    # Distinguish a target from a reference even if both share a name.
    # Leave shared-key roles to the model instead of hiding one purpose.
    name = field["field"]
    if any(e["child"] == table and e["reference"] == name for e in links.values()):
        return None
    for key, edge in links.items():
        if (
            edge["parent"] == table
            and edge["target"] == name
            and edge.get("parent_rows") == rows
            and edge.get("matched_child_rows")
        ):
            return dict(text=f"Identifier of this {noun} record.", refs=[key])
    return None
