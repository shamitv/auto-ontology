# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""A fallback may preserve an explicit role without reading a restricted value."""

import pytest

from py_ontology.documentation import review, roles


@pytest.mark.parametrize(
    "text",
    [
        "Name of the agency recorded on this agency record.",
        "The agency's name as stored here.",
        "Recorded name of this agency.",
        "Name for the agency in this table.",
        "The name on this agency record.",
        "Name associated with the agency.",
    ],
)
def test_record_filler_cannot_replace_whose_name(text: str) -> None:
    assert roles.loses_name_role(text, "Agencies", "representative_name")


@pytest.mark.parametrize(
    "text",
    [
        "Name of the representative recorded on this agency record.",
        "The agency's name for its liaison.",
        "Name of the person acting for this agency.",
    ],
)
def test_meaningful_qualifiers_survive(text: str) -> None:
    assert not roles.loses_name_role(text, "Agencies", "representative_name")


@pytest.mark.parametrize(
    "label,bad,expected",
    [
        (
            "Address",
            "The home address of the delegate.",
            "Address associated with this delegate.",
        ),
        (
            "HostName",
            "Name of the delegate in this table.",
            "Host name recorded for this delegate.",
        ),
        (
            "office_name",
            "The delegate's name.",
            "Office name recorded for this delegate.",
        ),
    ],
)
@pytest.mark.parametrize("verified", [False, True])
def test_disputed_sensitive_role_requires_fresh_vote(
    label: str, bad: str, expected: str, verified: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts = {
        "T": {"table": "Delegates"},
        "C0": {"field": label, "withheld": "restricted field"},
    }
    author = review.Author()
    calls = []

    def ask(data: dict, *, review: bool) -> dict:
        calls.append(data)
        if not review:
            return {"C0": definition(text=bad, basis="inferred", refs=[])}
        return {
            "C0": verdict(
                text="",
                decision="accept" if verified or len(calls) == 2 else "withhold",
                issue="",
                basis="inferred",
                refs=[],
            )
        }

    definition, verdict = review.Definition, review.Verdict
    monkeypatch.setattr(author, "ask", ask)
    result = review.describe(author, {"evidence": facts, "slots": {"C0": label}})["C0"]
    assert len(calls) == 3 and calls[1]["conflicts"]["C0"]
    assert calls[-1]["verify"] and calls[-1]["draft"]["C0"]["text"] == expected
    assert result["status"] == ("reviewed" if verified else "withheld")
    assert result["text"] == (expected if verified else "")


def test_disputed_fields_never_guess_from_unfamiliar_or_unsafe_labels() -> None:
    facts = {
        "T": {"table": "Delegates"},
        "C0": {"field": "label", "withheld": "restricted field"},
    }
    for name in [
        "label",
        "name",
        "delegate_name",
        "x<y>name",
        "AddressType",
        "name; delete",
    ]:
        facts["C0"]["field"] = name
        assert roles.field_alternative(facts["C0"], facts["T"]["table"]) is None
    assert roles.field_alternative({"field": "Address"}, "Delegates") is None
    assert (
        roles.field_alternative(
            {"field": "Address", "withheld": "restricted field"}, "x/y"
        )
        is None
    )
