# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Infer roles from scoped groups of address field names."""

from __future__ import annotations

import re

from . import roles
from ._snapshot import Record, Table, field_label
from .provider import Relation, Scope

SUBDIVISION = "geographic subdivision"
RECIPIENT = "delivery recipient"
_SHIPPING = {"ship", "ship to", "shipping", "deliver to", "delivery"}
_DELIVERY = _SHIPPING | {"mail to"}
_POSTAL = {"postal code", "postcode", "post code", "zip code", "zipcode"}
_ADDRESS = {"address", "street address"}
_POSTAL_QUALIFIERS = _DELIVERY | {
    "billing",
    "bill to",
    "mailing",
    "home",
    "office",
    "business",
    "work",
    "return",
}
_SUBDIVISIONS = {"region", "state", "province", "county", "district", "prefecture"}
_LOCALITY = {"city", "town", "locality", "municipality"}
_COUNTRY = {"country", "country code"}
_COMPANIONS = (_LOCALITY, _COUNTRY, _ADDRESS | _POSTAL)
_SHORT_FORM = r"(?:codes?|abbreviations?)"
_FORMAT_ALTERNATIVES = re.compile(
    rf"\b(?:{_SHORT_FORM} or (?:a )?(?:full )?names?|"
    rf"(?:full )?names? or (?:an? )?{_SHORT_FORM})\b"
)
# Accept short role descriptions in either word order. Just mentioning
# a recipient somewhere in a sentence about another party is insufficient.
_PARTY = (
    r"(?:(?:intended|delivery|shipment|shipping) )?"
    r"(?:recipient|addressee|consignee|receiving party)"
)
_RECIPIENT_NAME = re.compile(
    rf"(?:the )?(?:name (?:of|for) (?:the )?{_PARTY}|{_PARTY}(?: s)? name)"
    r"(?: (?:at|for|on) (?:the |this )?(?:(?:delivery|shipping|ship to|destination) address"
    r"|(?:shipping |delivery )?destination|shipment|delivery))?"
)


def _destination(prefix: str, relation: Relation) -> bool:
    """A name may identify a record, vessel or site instead of an addressee."""
    if prefix not in _DELIVERY:
        return False
    record = field_label(relation.name)
    if (
        record in {prefix, prefix + "s"}
        or (prefix == "delivery" and record == "deliveries")
        or re.search(
            r"\b(?:carriers?|couriers?|compan(?:y|ies)|services?|providers?)$", record
        )
    ):
        return False
    for field in relation.columns:
        label = field_label(field)
        component = label.removeprefix(prefix + " ")
        if re.fullmatch(r"(?:recipient|addressee|consignee)(?: name)?", component):
            return False
        if component != label and (
            component.endswith(" name") or component in {"id", "number", "code"}
        ):
            return False
        if prefix == "ship" and re.search(
            r"\b(?:vessels?|ships?|fleet|hull|imo|mmsi)\b", record + " " + component
        ):
            return False
    return True


def _profiled_text(fact: Record) -> bool:
    return bool(
        fact.get("coverage") == "full"
        and not fact.get("withheld")
        and not fact.get("primary_key")
        and not fact.get("measure")
        and not fact.get("mixed_storage")
        and (fact.get("text_shapes") or fact.get("mixed_text_shapes"))
        and fact.get("rows", 0) > fact.get("nulls", 0) + fact.get("blanks", 0)
    )


def _postal_context(
    prefix: str, names: dict[str, str], profiles: dict[str, Record], keys: set[str]
) -> None:
    """Support a qualified postal field with three other scoped identifiers."""
    if prefix not in _POSTAL_QUALIFIERS:
        return
    family = []
    for labels in (_POSTAL, _ADDRESS, _LOCALITY, _COUNTRY):
        matches = [field for field, label in names.items() if label in labels]
        if len(matches) != 1 or matches[0] not in profiles:
            return
        family.append(matches[0])
    field, *companions = family
    fact = profiles[field]
    if (
        field in keys
        or fact.get("primary_key")
        or fact.get("measure")
        or fact.get("withheld") != "restricted field"
        or fact.get("coverage") != "skipped"
    ):
        return
    fact["postal_context"] = dict(qualifier=prefix, companions=companions)


def _annotate_group(
    relation: Relation,
    prefix: str,
    names: dict[str, str],
    profiles: dict[str, Record],
    keys: set[str],
) -> None:
    companions = []
    for group in _COMPANIONS:
        matches = [field for field, label in names.items() if label in group]
        if not matches:
            return
        companions.append(matches[0])
    if prefix != "ship" or _destination(prefix, relation):
        _postal_context(prefix, names, profiles, keys)
    roles = {SUBDIVISION: _SUBDIVISIONS}
    if "name" in names.values() and _destination(prefix, relation):
        roles[RECIPIENT] = {"name"}
    for role, labels in roles.items():
        candidates = [name for name, label in names.items() if label in labels]
        if len(candidates) != 1 or candidates[0] in keys:
            continue
        fact = profiles.get(candidates[0], {})
        if _profiled_text(fact):
            fact["address_role"] = dict(role=role, companions=companions)
            if role == RECIPIENT:
                # Carry only the matching labels into a restricted address's
                # retry, even if its recipient belongs to another batch.
                for field, component in names.items():
                    address = profiles.get(field, {})
                    if (
                        component == "address"
                        and field not in keys
                        and address.get("withheld") == "restricted field"
                    ):
                        address["delivery_context"] = [
                            candidates[0],
                            *(n for n in companions if n != field),
                        ]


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
            label = field_label(name)
            if not re.fullmatch(r"[a-z]+(?: [a-z]+){0,4}", label):
                continue
            prefix, _, component = label.rpartition(" ")
            if label.endswith(
                (
                    "postal code",
                    "post code",
                    "zip code",
                    "country code",
                    "street address",
                )
            ):
                prefix, _, first = prefix.rpartition(" ")
                component = first + " " + component
            groups.setdefault(prefix, {})[name] = component
        keys = (
            table.keys
            | table.composite_refs
            | {k for key in relation.keys for k in key}
        )
        profiles = {
            name: table.facts[slot]
            for slot, name in table.packet["slots"].items()
            if slot.startswith("C") and slot in table.facts
        }
        for prefix, names in groups.items():
            _annotate_group(relation, prefix, names, profiles, keys)


def guidance(slot: str, facts: Record) -> Record | None:
    if slot.startswith("C") and facts[slot].get("address_role"):
        if facts[slot]["address_role"]["role"] == RECIPIENT:
            return dict(text="Name of the recipient at the delivery address.", refs=[])
        prefix, _, _ = field_label(facts[slot]["field"]).rpartition(" ")
        return dict(
            text=f"Geographic subdivision of the {prefix or 'recorded'} address.",
            refs=[],
        )
    return None


def postal_alternative(field: Record) -> Record | None:
    """Use the address qualifier, without guessing a country or code format."""
    context = field.get("postal_context")
    if not context:
        return None
    qualifier = context["qualifier"]
    label = "shipping" if qualifier == "ship" else qualifier.replace(" ", "-")
    return dict(text=f"Postal code for the {label} address.", refs=[])


_POSTAL_WORDS = frozenset(
    "a an the this of associated with on at in for its s as inferred related to "
    "postal code post postcode location address destination record recorded stored "
    "provided supplied designated used".split()
)


def _postal_problem(prose: str, profile: Record, table: str) -> str:
    # Keep the definition to the local record and the supported address role.
    # An extra claim about origin, uncertainty or format needs other evidence.
    qualifier = profile["postal_context"]["qualifier"]
    accepted = _SHIPPING if qualifier in _SHIPPING else {qualifier}
    if not any(re.search(rf"\b{re.escape(label)}\b", prose) for label in accepted):
        return "Preserve the postal field's address qualifier"
    if not re.search(r"\b(?:(?:postal|post|zip) code|postcode|zipcode)\b", prose):
        return "Explain the postal role supported by the address labels"
    allowed = _POSTAL_WORDS.union(
        roles._record(table).split(), *[q.split() for q in accepted]
    )
    if re.search(r"\bzip ?code\b", field_label(profile["field"])):
        allowed = allowed.union({"zip", "zipcode"})
    if set(prose.split()) - allowed:
        return "Keep only the postal role. Values, source and format are unverified"
    return ""


def problem(slot: str, text: str, facts: Record) -> str:
    """Preserve the supported role in both authored text and reviewer edits."""
    profile = facts[slot]
    if not (profile.get("address_role") or profile.get("postal_context")):
        return ""
    prose = " ".join(re.findall(r"[a-z]+", text.casefold()))
    if profile.get("postal_context"):
        return _postal_problem(prose, profile, facts["T"]["table"])
    words = set(prose.split())
    if profile["address_role"]["role"] == RECIPIENT:
        if not _RECIPIENT_NAME.fullmatch(prose):
            return "Identify the delivery recipient by role without assuming identity or receipt"
        return ""
    prefix, _, label = field_label(profile["field"]).rpartition(" ")
    # Preserve the address qualifier even when its siblings are in another
    # batch. Allow the last verb to be spelled out (e.g. bill -> billing).
    if prefix and not re.search(
        rf"\b{re.escape(prefix)}(?:{prefix[-1]}?ing)?\b", prose
    ):
        return "Keep the address qualifier from the field and its companions"
    # A short uppercase string need not be a code. Do not prescribe a
    # single representation when observed shapes differ. An alternative
    # between subdivisions does not express a choice between formats.
    if (
        profile.get("mixed_text_shapes") or len(profile.get("text_shapes", {})) > 1
    ) and re.search(rf"\b{_SHORT_FORM}\b", _FORMAT_ALTERNATIVES.sub("", prose)):
        return "Describe the geographic subdivision without claiming a uniform format"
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
