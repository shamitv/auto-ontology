# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Restricted postal fields can use scoped labels without disclosing values."""

from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import addresses, evidence, grounding, provider, review
from py_ontology.documentation._snapshot import Table


def _scope(fields: list[str], **options: object) -> provider.Scope:
    table = dict(
        id="p", name="Parcels", columns=[dict(id=f, name=f) for f in fields], **options
    )
    return provider.Scope.from_catalog(
        dict(database_name="depot", fingerprint="revision", tables=[table], links=[])
    )


@pytest.mark.parametrize("examples", [False, True])
@pytest.mark.parametrize("suffix", ["PostalCode", "Postcode", "ZipCode", "_post_code"])
def test_wide_family_keeps_labels_and_skips_restricted_values(
    tmp_path: Path, suffix: str, examples: bool
) -> None:
    path = tmp_path / "depot.sqlite"
    siblings = ["MailingStreetAddress", "MailingLocality", "MailingCountryCode"]
    postal = "Mailing" + suffix
    fields = [postal, *(f"extra{i}" for i in range(review.MAX_FIELDS)), *siblings]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE Parcels (" + ", ".join(f + " TEXT" for f in fields) + ")"
        )
        db.executemany(
            f"INSERT INTO Parcels({postal},MailingStreetAddress,MailingLocality,MailingCountryCode)"
            " VALUES(?,?,?,?)",
            [("private postal value", "private street", "West", "XX")] * 15,
        )
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        packet = evidence.for_scope(
            provider.SQLiteProvider(db), _scope(fields), include_examples=examples
        )["p"]
    assert packet["evidence"]["C0"] == dict(
        field=postal,
        type="TEXT",
        coverage="skipped",
        withheld="restricted field",
        postal_context=dict(qualifier="mailing", companions=siblings),
    )
    assert "private" not in str(packet)


def test_postal_code_cannot_supply_its_own_address_or_override_keys() -> None:
    fields = [
        "bill_to_postal_code",
        "bill_to_address",
        "bill_to_town",
        "bill_to_country",
    ]

    def eligible(
        names: list[str],
        *,
        kind="table",
        keys=(),
        omitted=(),
        coverage="full",
        failed=False,
        **changes: object,
    ) -> bool:
        slots = {f"C{i}": name for i, name in enumerate(names)}
        facts = {k: dict(field=name) for k, name in slots.items()}
        facts["T"] = dict(coverage=coverage, failed_checks=failed, omissions=omitted)
        facts["C0"].update(coverage="skipped", withheld="restricted field")
        facts["C0"].update(changes)
        table = Table(dict(slots=slots, evidence=facts))
        addresses.annotate(
            {"p": table}, _scope(names, unique_keys=keys, table_type=kind)
        )
        return "postal_context" in facts["C0"]

    assert eligible(fields)
    for i in range(1, len(fields)):
        assert not eligible(fields[:i] + fields[i + 1 :])
        assert not eligible(
            [*fields[:i], fields[i].replace("bill_to", "office"), *fields[i + 1 :]]
        )
    assert not eligible([*fields, "BillToPostcode"])
    assert not eligible([*fields, "BillToCity"])
    assert not eligible([n.removeprefix("bill_to_") for n in fields])
    assert not eligible([n.replace("bill_to", "custom") for n in fields])
    assert not eligible(fields, kind="view")
    assert not eligible(fields, keys=[[fields[0]]])
    assert not eligible(fields, primary_key=True)
    assert not eligible(fields, coverage="sample")
    assert not eligible(fields, omitted=["relationship budget"])
    assert not eligible(fields, failed=True)
    assert not eligible(fields, withheld="minimum support")
    assert not eligible(fields, withheld=None)
    assert not eligible(fields, measure={"role": "quantity"})


def test_foreign_key_precedes_postal_inference(tmp_path: Path) -> None:
    path = tmp_path / "depot.sqlite"
    fields = [
        "code",
        "delivery_postal_code",
        "delivery_address",
        "delivery_city",
        "delivery_country",
    ]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE Parcels(code TEXT PRIMARY KEY,
                delivery_postal_code TEXT REFERENCES Parcels(code),
                delivery_address TEXT, delivery_city TEXT, delivery_country TEXT);
            INSERT INTO Parcels VALUES ('A','A','B','C','D');
        """)
    link = ("Parcels", fields[1], "Parcels", fields[0])
    scope = replace(_scope(fields), links=(link,), declared=frozenset([link]))
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        facts = evidence.for_scope(
            provider.SQLiteProvider(db), scope, include_examples=True
        )["p"]["evidence"]
    assert facts["C1"]["withheld"] == "restricted field"
    assert "postal_context" not in facts["C1"]


def _packet() -> dict:
    fields = [
        "mailing_postal_code",
        "priority",
        "mailing_address",
        "mailing_city",
        "mailing_country",
    ]
    slots = {f"C{i}": name for i, name in enumerate(fields)}
    facts = {k: dict(field=name, coverage="skipped") for k, name in slots.items()}
    facts["T"] = dict(table="Parcels", coverage="full", rows=42)
    facts["C0"]["withheld"] = "restricted field"
    facts["C1"]["all_value_counts"] = [["sample marker", 42]]
    addresses.annotate({"p": Table(dict(slots=slots, evidence=facts))}, _scope(fields))
    # The companion labels must still work when their profiles are in another batch.
    return dict(
        slots={s: slots[s] for s in ("C0", "C1")},
        evidence={s: facts[s] for s in ("T", "C0", "C1")},
    )


def _client(monkeypatch: pytest.MonkeyPatch, *responses: dict) -> Mock:
    model = Mock()
    model.invoke.side_effect = [
        SimpleNamespace(content=json.dumps(reply), usage_metadata={})
        for reply in responses
    ]
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    return model


_UNCLEAR = dict(text="Basic role unknown.", basis="unresolved", refs=[])
_VALID = dict(text="Postcode for the mailing address.", basis="inferred", refs=[])
_NEIGHBOR = dict(text="Handling priority of the parcel.", basis="inferred", refs=[])
_ACCEPT = dict(text="", issue="", decision="accept", basis="inferred", refs=[])


@pytest.mark.parametrize("source", ["author", "reviewer", "vague"])
@pytest.mark.parametrize("vote", [True, False, "true", None])
def test_uncertain_postal_role_gets_one_independent_vote(
    monkeypatch: pytest.MonkeyPatch, source: str, vote: object
) -> None:
    draft = _UNCLEAR
    decision = _ACCEPT
    if source == "reviewer":
        draft = _VALID
        decision = dict(_UNCLEAR, decision="revise", issue="Values unavailable.")
    elif source == "vague":
        draft = dict(_VALID, text="Role unclear, possibly a mailing postal code.")
    model = _client(
        monkeypatch,
        dict(C0=draft, C1=_NEIGHBOR),
        dict(C0=decision, C1=_ACCEPT),
        dict(C0=vote),
    )
    author = review.Author()
    result = review.describe(author, _packet())
    first, check, retry = [
        json.loads(c.args[0][1].content) for c in model.invoke.call_args_list
    ]
    assert "postal_context" not in str(first) + str(check)
    assert "sample marker" not in str(retry)
    assert retry["verify"] and set(retry["slots"]) == {"C0"}
    assert retry["draft"] == retry["suggestions"]
    assert retry["draft"]["C0"] == dict(
        text="Postal code for the mailing address.", refs=[], basis="inferred"
    )
    assert set(retry["evidence"]) == {"T", "C0"}
    assert retry["evidence"]["C0"]["postal_context"]["companions"] == [
        "mailing_address",
        "mailing_city",
        "mailing_country",
    ]
    assert author.usage["retried_slots"] == author.usage["local_redrafts"] == 1
    assert result["C1"]["status"] == "reviewed"
    if vote is True:
        assert result["C0"]["status"] == "reviewed" and result["C0"]["refs"] == ["C0"]
        assert result["C0"]["text"] == retry["draft"]["C0"]["text"]
    else:
        assert result["C0"]["status"] == "withheld" and not result["C0"]["text"]


@pytest.mark.parametrize("draft", [_VALID, _UNCLEAR])
def test_no_extra_call_when_already_clear_or_missing_support(
    monkeypatch: pytest.MonkeyPatch, draft: dict
) -> None:
    packet = _packet()
    if draft == _UNCLEAR:
        del packet["evidence"]["C0"]["postal_context"]
    model = _client(
        monkeypatch, dict(C0=draft, C1=_NEIGHBOR), dict(C0=_ACCEPT, C1=_ACCEPT)
    )
    result = review.describe(review.Author(), packet)["C0"]
    assert result["status"] == ("reviewed" if draft == _VALID else "unresolved")
    assert model.invoke.call_count == 2


def test_verification_budget_exhaustion_preserves_neighbors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _client(monkeypatch, dict(C0=_UNCLEAR, C1=_NEIGHBOR), dict(C0=_ACCEPT, C1=_ACCEPT))
    author = review.Author(calls_left=2)
    result = review.describe(author, _packet())
    assert author.usage["budget_gaps"] == 1
    assert result["C0"]["status"] == "withheld" and result["C1"]["status"] == "reviewed"


@pytest.mark.parametrize(
    "text",
    [
        "The mailing postal code is not known.",
        "Possibly a mailing postal code.",
        "Restricted field whose basic role is unclear.",
        "Postal code for the office address.",
        "Postal code used for mailing and delivery.",
        "Postal code for the address.",
        "Five-digit mailing postal code.",
        "ZIP code for the mailing address.",
        "Mailing postal code taken from the sender's address.",
    ],
)
def test_postal_claims_need_the_right_qualifier_and_no_assumptions(text: str) -> None:
    facts = _packet()["evidence"]
    assert addresses.problem("C0", text, facts)


def test_alias_detection_does_not_hide_unrelated_fields(tmp_path: Path) -> None:
    path = tmp_path / "depot.sqlite"
    fields = ["compost_code", "gzip_codec", "unzip_code", "post_codec", "OfficeZIPCode"]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE Parcels(compost_code, gzip_codec, unzip_code, post_codec, OfficeZIPCode);
            INSERT INTO Parcels VALUES ('a','b','c','d','private postal value');
        """)
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        facts = evidence.for_scope(
            provider.SQLiteProvider(db), _scope(fields), include_examples=True
        )["p"]["evidence"]
    assert all(facts[f"C{i}"]["coverage"] == "full" for i in range(4))
    assert facts["C4"]["withheld"] == "restricted field"
    assert "private postal value" not in str(facts)


def test_vessel_address_does_not_imply_delivery() -> None:
    fields = [
        "ship_postal_code",
        "ship_address",
        "ship_city",
        "ship_country",
        "hull_number",
    ]
    slots = {f"C{i}": name for i, name in enumerate(fields)}
    facts = {k: dict(field=name, coverage="skipped") for k, name in slots.items()}
    facts["T"] = dict(table="Parcels", coverage="full")
    facts["C0"]["withheld"] = "restricted field"
    addresses.annotate({"p": Table(dict(slots=slots, evidence=facts))}, _scope(fields))
    assert "postal_context" not in facts["C0"]


def test_declined_postal_wording_is_not_offered_for_another_vote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = dict(_VALID, text="Postal code for the mailing address.")
    declined = dict(
        _ACCEPT, decision="withhold", issue="Cannot establish this meaning."
    )
    repeated = dict(original, text=original["text"].upper().rstrip("."))
    model = _client(
        monkeypatch,
        dict(C0=original, C1=_NEIGHBOR),
        dict(C0=declined, C1=_ACCEPT),
        dict(C0=repeated),
        dict(C0=_ACCEPT),
    )
    result = review.describe(review.Author(), _packet())["C0"]
    retry = json.loads(model.invoke.call_args_list[2].args[0][1].content)
    assert "suggestions" not in retry and "draft" not in retry
    assert result["status"] == "withheld" and "repeated" in result["issue"]


def test_mixed_retry_cannot_exchange_roles_or_lose_an_unrelated_correction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unsafe = dict(
        _VALID,
        text="Postal code for the delivery address.",
        decision="revise",
        issue="Assume the destination.",
    )
    model = _client(
        monkeypatch,
        dict(C0=_UNCLEAR, C1=dict(_NEIGHBOR, text="Mandatory priority.")),
        dict(C0=_ACCEPT, C1=_ACCEPT),
        dict(C1=_NEIGHBOR),
        dict(C0=unsafe, C1=_ACCEPT),
    )
    results = review.describe(review.Author(), _packet())
    redraft, retry = [
        json.loads(c.args[0][1].content) for c in model.invoke.call_args_list[2:]
    ]
    assert set(redraft["slots"]) == {"C1"}
    assert set(retry["draft"]) == {"C0", "C1"} and "verify" not in retry
    assert results["C0"]["status"] == "withheld" and not results["C0"]["text"]
    assert results["C1"]["status"] == "reviewed"


@pytest.mark.parametrize(
    "prefix", ["billing", "bill_to", "shipping", "deliver_to", "mailing", "return"]
)
def test_postal_fallback_preserves_the_actual_qualifier(prefix: str) -> None:
    fields = [
        prefix + "_" + part for part in ("postal_code", "address", "city", "country")
    ]
    slots = {f"C{i}": n for i, n in enumerate(fields)}
    facts = {k: dict(field=v, coverage="skipped") for k, v in slots.items()}
    facts["T"] = dict(table="Parcels", coverage="full")
    facts["C0"]["withheld"] = "restricted field"
    addresses.annotate({"p": Table(dict(slots=slots, evidence=facts))}, _scope(fields))
    hint = addresses.postal_alternative(facts["C0"])
    assert hint and prefix.replace("_", "-") in hint["text"]
    item = review.Definition(**hint, basis="inferred")
    assert not review._problem("C0", item, facts, grounding.context(facts))
