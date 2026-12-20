# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Address context must stay local to one scoped address family."""

from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import (
    addresses,
    evidence,
    grounding,
    provider,
    review,
    roles,
)
from py_ontology.documentation._snapshot import Table


def _scope(fields: list[str], record: str = "Plots", **extra: object) -> provider.Scope:
    relation = dict(
        id="plot", name=record, columns=[dict(id=f, name=f) for f in fields], **extra
    )
    return provider.Scope.from_catalog(
        dict(
            database_name="survey", fingerprint="revision", tables=[relation], links=[]
        )
    )


@pytest.mark.parametrize("examples", [False, True])
def test_sibling_labels_survive_wide_schema_without_values(
    tmp_path: Path, examples: bool
) -> None:
    path = tmp_path / "survey.sqlite"
    fillers = [f"label{i}" for i in range(review.MAX_FIELDS)]
    siblings = ["site_city", "site_country", "site_address"]
    fields = ["site_province", *fillers, *siblings]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE Plots (" + ", ".join(f + " TEXT" for f in fields) + ")"
        )
        db.executemany(
            "INSERT INTO Plots(site_province,site_city,site_country,site_address) VALUES(?,?,?,?)",
            [
                (v, "secret locality", "secret country", "secret address")
                for v in ["AB", "Long name", None] * 12
            ],
        )
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        packet = evidence.for_scope(
            provider.SQLiteProvider(db), _scope(fields), include_examples=examples
        )["plot"]
    field = packet["evidence"]["C0"]
    assert field["address_role"] == dict(
        role="geographic subdivision", companions=siblings
    )
    assert len(field["text_shapes"]) == 2 and field["nulls"] == 12
    batch = {"T": packet["evidence"]["T"], "C0": field}
    hint = addresses.guidance("C0", batch)
    assert hint and not addresses.problem("C0", hint["text"], batch)
    assert not addresses.problem("C0", "Province where the site is located.", batch)
    assert "geographic" in addresses.problem("C0", "Province of this site.", batch)
    for text in (
        "Province code in the site address.",
        "State or province code of the site address.",
        "Abbreviation for the state or province of the site address.",
        "Province code in the site address, sometimes missing.",
    ):
        assert "format" in addresses.problem("C0", text, batch)
    for text in (
        "Province name or code of the site address.",
        "Province of the site address as an abbreviation or a full name.",
    ):
        assert not addresses.problem("C0", text, batch)
    assert not addresses.problem("C0", "State or province of the site address.", batch)
    assert "no value" in grounding.observation("C0", batch)[0]
    assert addresses.guidance("T", batch) is None
    assert not addresses.problem("T", "A plot in the survey.", batch)


def test_qualified_address_roles_cannot_be_exchanged() -> None:
    names = [
        prefix + field
        for prefix in ("Bill", "Ship")
        for field in ("District", "City", "Country", "PostalCode")
    ]
    facts = dict(T=dict(coverage="full"))
    for index in (0, 4):
        facts[f"C{index}"] = dict(
            field=names[index],
            coverage="full",
            rows=10,
            text_shapes={"long string": 10},
        )
    table = Table(dict(slots={f"C{i}": n for i, n in enumerate(names)}, evidence=facts))
    addresses.annotate({"plot": table}, _scope(names))
    for slot, other, qualifier in (("C0", "C4", "billing"), ("C4", "C0", "shipping")):
        hint = addresses.guidance(slot, facts)
        assert hint
        for text in (hint["text"], f"District of the {qualifier} address."):
            assert not addresses.problem(slot, text, facts)
            assert "qualifier" in addresses.problem(other, text, facts)
        assert "qualifier" in addresses.problem(slot, "District of the address.", facts)


@pytest.mark.parametrize("decision", ["accept", "withhold"])
def test_reviewer_cannot_strip_the_geographic_role(
    monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    packet = dict(
        slots={"C0": "Province"},
        evidence={
            "T": dict(table="Sites", coverage="full", rows=8),
            "C0": dict(
                field="Province",
                rows=8,
                nulls=2,
                coverage="full",
                mixed_text_shapes=True,
                address_role=dict(
                    role="geographic subdivision",
                    companions=["Town", "Country", "Address"],
                ),
            ),
        },
    )
    author = review.Author()
    requests = []
    vague = review.Verdict(
        decision="revise",
        text="Province of this site.",
        refs=[],
        basis="inferred",
        issue="Avoid claiming a uniform abbreviation.",
    )
    checked = review.Verdict(
        decision=decision, text="", issue="", refs=[], basis="inferred"
    )

    def ask(data: dict, *, review: bool) -> dict:
        requests.append(data)
        if not review:
            return {"C0": draft}
        return {"C0": checked if data.get("verify") else vague}

    draft = review.Definition(
        text="Province code for the address.", basis="inferred", refs=[]
    )
    monkeypatch.setattr(author, "ask", ask)
    result = review.describe(author, packet)["C0"]
    initial, verdict, retry = requests
    assert "format" in verdict["conflicts"]["C0"]
    assert "geographic" in retry["issues"]["C0"]
    assert retry["verify"] and retry["draft"] == initial["suggestions"]
    assert author.usage["blocked_revisions"] == 1
    if decision == "accept":
        assert result["status"] == "reviewed" and result["refs"] == ["C0"]
        assert result["text"].startswith("Geographic subdivision")
        assert "no value" in result["text"]
    else:
        assert result["status"] == "withheld" and not result["text"]


def test_foreign_key_role_precedes_address_inference(tmp_path: Path) -> None:
    path = tmp_path / "survey.sqlite"
    fields = ["site", "district", "town", "country", "postal_code"]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE Plots(site TEXT PRIMARY KEY, district TEXT REFERENCES Plots(site),
                               town TEXT, country TEXT, postal_code TEXT);
            INSERT INTO Plots VALUES ('west', 'west', 'a', 'b', 'c'),
                                     ('east', 'west', 'd', 'e', 'f');
        """)
    link = ("Plots", "district", "Plots", "site")
    scope = replace(_scope(fields), links=(link,), declared=frozenset([link]))
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        facts = evidence.for_scope(
            provider.SQLiteProvider(db), scope, include_examples=True
        )["plot"]["evidence"]
    assert facts["L0"]["matched_child_rows"] == 2
    assert not addresses.guidance("C1", facts)
    assert not addresses.problem("C1", "Area code for the operations group.", facts)


@pytest.mark.parametrize(
    "fields,competing",
    [
        (["region", "city", "country", "postalCode"], "state"),
        (["DepotDistrict", "DepotTown", "DepotCountry", "DepotAddress"], "DepotState"),
        (
            ["ShipToName", "ShipToCity", "ShipToCountry", "ShipToAddress"],
            "ship_to_name",
        ),
    ],
)
def test_ambiguous_or_unverified_roles_are_left_open(
    fields: list[str], competing: str
) -> None:
    def check(
        names: list[str], *, keys=(), kind="table", failed=False, **overrides: object
    ) -> bool:
        profile = dict(
            field=names[0],
            coverage="full",
            rows=10,
            text_shapes={"short uppercase string": 10},
        )
        profile.update(overrides)
        facts = dict(T=dict(coverage="full", failed_checks=failed), C0=profile)
        table = Table(
            dict(slots={f"C{i}": n for i, n in enumerate(names)}, evidence=facts)
        )
        addresses.annotate(
            {"plot": table}, _scope(names, pk=list(keys), table_type=kind)
        )
        return bool(addresses.guidance("C0", facts))

    assert check(fields)
    assert not check(fields[:-1])
    assert not check(["SalesRegion", *fields[1:]])
    assert not check([fields[0] + "Id", *fields[1:]])
    assert not check([*fields, competing])
    assert not check(fields, keys=[fields[0]])
    assert not check(fields, failed=True)
    assert not check(fields, kind="view")
    assert not check(fields, coverage="sample")
    assert not check(fields, withheld="restricted field")
    assert not check(fields, mixed_storage=True)
    assert not check(fields, nulls=10)
    assert not check(fields, blanks=10)
    assert not check(fields, text_shapes={})
    assert not check(fields, measure={"role": "count"})


@pytest.mark.parametrize("examples", [False, True])
def test_delivery_name_and_subdivision_have_separate_roles(
    tmp_path: Path, examples: bool
) -> None:
    path = tmp_path / "survey.sqlite"
    fillers = [f"label{i}" for i in range(review.MAX_FIELDS)]
    siblings = ["delivery_town", "delivery_country_code", "delivery_street_address"]
    fields = ["delivery_name", *fillers, "delivery_county", *siblings]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE Plots (" + ", ".join(f + " TEXT" for f in fields) + ")"
        )
        db.executemany(
            "INSERT INTO Plots(delivery_name,delivery_county,delivery_town,"
            "delivery_country_code,delivery_street_address) VALUES(?,?,?,?,?)",
            [("Research lab", "West", "private town", "XX", "private street")] * 12,
        )
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        facts = evidence.for_scope(
            provider.SQLiteProvider(db), _scope(fields), include_examples=examples
        )["plot"]["evidence"]
    assert facts["C0"]["address_role"] == dict(
        role="delivery recipient", companions=siblings
    )
    assert facts[f"C{len(fillers) + 1}"]["address_role"] == dict(
        role="geographic subdivision", companions=siblings
    )
    assert facts[f"C{len(fields) - 1}"]["withheld"] == "restricted field"
    batch = {s: facts[s] for s in ("T", "C0")}
    hint = addresses.guidance("C0", batch)
    assert hint and not hint["refs"] and "recipient" in hint["text"]
    for text in (
        hint["text"],
        "Name of the intended recipient.",
        "Delivery addressee’s name.",
        "Name of the receiving party at the shipping address.",
        "Name of the recipient at the shipping destination.",
    ):
        assert not addresses.problem("C0", text, batch)
    for text in (
        "Name under which the parcel was sent.",
        "Name of the carrier.",
        "Name of the sender or recipient.",
        "Customer company name used as the recipient.",
        "Name of the person who received the parcel.",
        "Name of the recipient who signed for the delivery.",
    ):
        assert "recipient" in addresses.problem("C0", text, batch)


@pytest.mark.parametrize(
    "prefix,expected",
    [
        ("ship", True),
        ("shipping", True),
        ("ship_to", True),
        ("deliver_to", True),
        ("mail_to", True),
        ("billing", False),
        ("ship_from", False),
        ("friendship", False),
        ("warehouse", False),
        ("carrier", False),
        ("", False),
    ],
)
def test_requires_explicit_destination_and_matching_family(
    prefix: str, expected: bool
) -> None:
    fields = [
        "_".join(filter(None, [prefix, label]))
        for label in ("name", "city", "country", "postcode")
    ]

    def supported(names: list[str], **options: object) -> bool:
        profile = dict(
            field=names[0], coverage="full", rows=15, text_shapes={"long string": 15}
        )
        table = Table(
            dict(
                slots={"C0": names[0]},
                evidence=dict(T=dict(coverage="full"), C0=profile),
            )
        )
        addresses.annotate({"plot": table}, _scope(names, **options))
        return bool(addresses.guidance("C0", table.facts))

    assert supported(fields) == expected
    assert not supported([*fields[:-1], "office_postcode"])
    assert not supported([*fields, "consignee_name"])
    assert not supported([*fields, f"{prefix}_contact_name"])
    assert not supported(fields, unique_keys=[[fields[0]]])
    assert not supported(fields, table_type="view")
    assert not supported(fields, record="ShippingCompanies")
    assert not supported(fields, record="DeliveryServices")
    assert not supported(fields, record="Carriers")
    if prefix == "ship":
        assert not supported([*fields, "vessel_registration"])
        assert not supported([*fields, "ship_id"])


@pytest.mark.parametrize("rewrite", [False, True])
@pytest.mark.parametrize("vote", [True, False])
def test_recipient_correction_requires_a_fresh_verdict(
    monkeypatch: pytest.MonkeyPatch, rewrite: bool, vote: bool
) -> None:
    fields = ["DeliverToName", "DeliverToCity", "DeliverToCountry", "DeliverToAddress"]
    packet = dict(
        slots={"C0": fields[0]},
        evidence=dict(
            T=dict(table="Plots", coverage="full", rows=15),
            C0=dict(
                field=fields[0],
                rows=15,
                coverage="full",
                text_shapes={"long string": 15},
            ),
        ),
    )
    addresses.annotate({"plot": Table(packet)}, _scope(fields))
    vague = "Name under which the shipment was sent."
    draft = dict(
        text="Name of the addressee." if rewrite else vague, refs=[], basis="inferred"
    )
    first = dict(
        text=vague if rewrite else "",
        refs=[],
        basis="inferred",
        decision="revise" if rewrite else "accept",
        issue="Clarify the role." if rewrite else "",
    )
    model = Mock()
    model.invoke.side_effect = [
        SimpleNamespace(content=json.dumps({"C0": reply}), usage_metadata={})
        for reply in (draft, first, vote)
    ]
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    result = review.describe(review.Author(), packet)["C0"]
    initial, check, retry = [c.args[0] for c in model.invoke.call_args_list]
    assert "delivery recipient" in initial[0].content
    assert "geographic subdivision" not in initial[0].content
    assert bool(json.loads(check[1].content)["conflicts"]) != rewrite
    final = json.loads(retry[1].content)
    assert final["verify"] and "recipient" in final["issues"]["C0"]
    assert final["draft"] == json.loads(initial[1].content)["suggestions"]
    if vote:
        assert result["status"] == "reviewed" and result["basis"] == "inferred"
        assert result["text"] == final["draft"]["C0"]["text"]
        assert result["refs"] == ["C0"]
    else:
        assert result["status"] == "withheld" and not result["text"]


@pytest.mark.parametrize("verified", [False, True])
def test_disputed_delivery_address_retains_its_role_across_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verified: bool
) -> None:
    path = tmp_path / "survey.sqlite"
    fields = [
        "shipping_name",
        "shipping_city",
        "shipping_country",
        *(f"other{i}" for i in range(review.MAX_FIELDS)),
        "shipping_address",
        "billing_address",
    ]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE Plots (" + ", ".join(f + " TEXT" for f in fields) + ")"
        )
        db.executemany(
            "INSERT INTO Plots(shipping_name,shipping_city,shipping_country,shipping_address)"
            " VALUES(?,?,?,?)",
            [("Research lab", "West", "XX", "private address")] * 15,
        )
    with closing(SQLiteDatabase(str(path), read_only=True)) as db:
        facts = evidence.for_scope(
            provider.SQLiteProvider(db), _scope(fields), include_examples=True
        )["plot"]["evidence"]
    slot = f"C{fields.index('shipping_address')}"
    profile = facts[slot]
    assert profile["withheld"] == "restricted field"
    assert profile["delivery_context"] == fields[:3]
    assert "delivery_context" not in facts[f"C{fields.index('billing_address')}"]
    assert roles.field_alternative(dict(profile, primary_key=True), "Plots") is None
    assert roles.field_alternative(dict(profile, withheld=None), "Plots") is None
    assert roles.field_alternative(dict(profile, delivery_context=[]), "Plots") is None

    # Replay just the disputed slot. The name and locality profiles are absent.
    bad = dict(text="Home address for this plot.", basis="inferred", refs=[])
    model = Mock()
    model.invoke.side_effect = [
        SimpleNamespace(content=json.dumps({slot: reply}), usage_metadata={})
        for reply in (bad, dict(bad, decision="accept", text="", issue=""), verified)
    ]
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    batch = dict(
        slots={slot: "shipping_address"}, evidence={"T": facts["T"], slot: profile}
    )
    item = review.describe(review.Author(), batch)[slot]
    first, check, retry = [c.args[0][1].content for c in model.invoke.call_args_list]
    assert all("private address" not in body for body in (first, check, retry))
    assert "suggestions" not in json.loads(first)
    assert "restricted" in json.loads(check)["conflicts"][slot]
    assert json.loads(retry)["verify"]
    assert item["status"] == ("reviewed" if verified else "withheld")
    assert item["text"] == ("Delivery address for this plot." if verified else "")
