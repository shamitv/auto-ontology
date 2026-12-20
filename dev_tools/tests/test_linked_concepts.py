# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Glossary evidence must distinguish homonyms, grains and competing derivations."""

from copy import deepcopy

from auto_ontology.dal.concepts import identity
from py_ontology.documentation.concepts import candidates


def _source(schema: str, name: str, kind: str = "table") -> dict:
    return dict(
        id=schema,
        schema_name=schema,
        name=name,
        table_type=kind,
        columns=[dict(id=schema + "-value", name="amount")],
    )


def _batch(table: dict, text: str, unit: str) -> dict:
    key = table["id"]
    return dict(
        table_id=key,
        proposals=[
            dict(target_id=target, stale=False, text=text, status="reviewed")
            for target in (key, key + "-value")
        ],
        evidence=dict(
            T=dict(table=table["name"]),
            C0=dict(field="amount", measure=dict(role="amount", unit=unit)),
        ),
    )


def test_same_label_different_grains_and_units() -> None:
    tables = [
        _source("quoted", "Rate.card"),
        _source("billed", "Rate.card"),
        _source("reports", 'By "period"', "view"),
    ]
    raw = dict(
        database_id="id",
        database_name="example",
        tables=tables,
        fingerprint="v1",
        links=[],
    )
    batches = [
        _batch(tables[0], "Standard price per service.", "minor units"),
        _batch(tables[1], "Final billed fee per call.", "major units"),
        _batch(tables[2], "Monthly sum of actual charges.", "major units"),
    ]
    derived = batches[2]["evidence"]
    source = dict(table_id="billed", schema="billed", table="Rate.card")
    derived["T"]["view"] = dict(status="resolved", row="One month.", sources=[source])
    ref = dict(source, column="amount", column_id="billed-value")
    derived["C0"]["lineage"] = dict(
        status="resolved", operation="sum", inputs=[ref], origins=[ref]
    )
    result = {item["anchor"]: item for item in candidates(raw, batches)}
    listed = result["quoted-value"]["payload"]
    actual = result["billed-value"]["payload"]
    monthly = result["reports-value"]["payload"]
    assert listed["unit"] != actual["unit"]
    assert listed["name"] != actual["name"]
    assert len(listed["links"]) == len(actual["links"]) == 1
    assert monthly["grain"] == "One month."
    anchor, origin = monthly["links"]
    assert anchor["role"] == "recorded_in"
    assert origin["role"] == "derived_from"
    assert origin["schema"] == "billed" and origin["column"] == "amount"
    assert origin["concept_id"] == identity("id", "billed-value")
    assert result["reports-value"]["evidence"]["operation"] == "sum"
    # An inconsistent scope, even with an otherwise valid field ID, cannot
    # license a derivation across identically named sources.
    corrupted = deepcopy(batches)
    corrupted[2]["evidence"]["C0"]["lineage"]["inputs"][0]["schema"] = "quoted"
    invalid = next(
        item for item in candidates(raw, corrupted) if item["anchor"] == "reports-value"
    )
    assert invalid["status"] == "unresolved"
    assert len(invalid["payload"]["links"]) == 1
