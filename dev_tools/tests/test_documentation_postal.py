# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Restricted postal fields can use scoped labels without disclosing values."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3

import pytest

from auto_ontology.connectors.sqlite import SQLiteDatabase
from py_ontology.documentation import addresses, evidence, provider, review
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
