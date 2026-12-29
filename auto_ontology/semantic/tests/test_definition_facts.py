# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Source metadata must reach both sides of the same definition check."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from auto_ontology.catalog.store.provenance import (
    SourceProperties,
    record_source_assertion,
)
from auto_ontology.dal import local_migrations, schema as s
from auto_ontology.dal.session import local_store, store
from auto_ontology.semantic import (
    attribute_descriptions as attributes,
    definition_facts as facts,
    definition_review as review,
    deterministic,
    term_extractor,
)
from auto_ontology.semantic.models import ColumnAttributeSpec
from auto_ontology.semantic.scope_evidence import ScopeEvidence


@pytest.fixture
def readings(tmp_path: Path) -> Iterator[None]:
    with local_store(tmp_path / "catalog.sqlite") as engine:
        local_migrations.upgrade(engine)
        write = store().query_write
        write(s.catalog_database.insert().values(id="db", name="db"))
        write(s.catalog_schema.insert().values(id="s", name="plant", database_id="db"))
        write(
            s.catalog_table.insert().values(
                id="t",
                name="Readings",
                schema_id="s",
                table_type="base table",
                description="draft table text",
            )
        )
        write(
            s.catalog_column.insert().values(
                id="c",
                name="Temperature",
                table_id="t",
                data_type="REAL",
                is_nullable=False,
                format="inferred format",
                description="draft column text",
                sample_values='["private sample"]',
            )
        )
        yield


def _assertion(key: str, origin: str, **properties: Any) -> None:
    store().query_write(
        s.catalog_source_assertion.insert().values(
            id=key,
            table_id="t",
            column_id="c",
            origin=origin,
            source="private path",
            revision="private revision",
            properties=properties,
        )
    )


def _read() -> facts.DefinitionFacts:
    return facts.load_definition_facts("t", {}, None, pii_columns=set())


@pytest.mark.parametrize("unit", ["Celsius", "Fahrenheit"])
def test_same_source_facts_reach_all_writers_and_review(
    readings: None, unit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _assertion("ddl", "schema", description=f"Air temperature in {unit}.")
    _assertion(
        "doc", "approved_document", unit=unit, sentinel={"value": "private sentinel"}
    )
    _assertion("inferred", "inference", unit="inferred unit")
    snapshot = _read()
    assert snapshot.fields["Temperature"] == {
        "schema": {"description": f"Air temperature in {unit}."},
        "approved_document": {"unit": unit},
        "type": "REAL",
        "nullable": False,
    }
    assert snapshot.table == {"name": "Readings", "schema_name": "plant"}
    item = review.TableReview(
        "t", "Readings", {"Temperature": "REAL"}, ScopeEvidence(), set(), facts=snapshot
    )
    physical = Mock(return_value={})
    monkeypatch.setattr(deterministic, "describe_columns", physical)
    deterministic._describe_column_batch(
        [{"name": "Temperature", "data_type": "REAL"}], {}, facts=snapshot
    )
    term = Mock(return_value=None)
    monkeypatch.setattr(term_extractor, "get_llm_client", Mock())
    monkeypatch.setattr(term_extractor, "invoke_with_structured_output", term)
    spec = ColumnAttributeSpec(
        source_column="Temperature",
        datatype="REAL",
        name="Temperature",
        column_description="draft column text",
    )
    term_extractor.extract_term(
        {"name": "Readings", "description": "draft table text"},
        {"definition_facts": snapshot},
        [spec],
    )
    row = {
        "table_id": "t",
        "table_name": "Readings",
        "column_id": "c",
        "column_name": "Temperature",
        "attribute_id": "a",
        "data_type": "REAL",
        "term_name": "Reading",
        "column_description": "draft column text",
        "term_description": "draft term text",
        "sample_values": '["private sample"]',
        "format": "inferred format",
    }
    attr = Mock(return_value={"Temperature": "Recorded air temperature."})
    monkeypatch.setattr(
        attributes, "fetch_attributes_to_describe", Mock(return_value=[row])
    )
    monkeypatch.setattr(
        attributes,
        "fetch_semantic_fk_ends",
        Mock(side_effect=AssertionError("unsafe links")),
    )
    monkeypatch.setattr(attributes, "describe_columns", attr)
    monkeypatch.setattr(
        attributes, "store_attribute_descriptions", Mock(return_value=1)
    )
    assert attributes.describe_column_attributes("db", reviews={"t": item}) == 1
    for prompt in (
        physical.call_args.args[1],
        term.call_args.args[1][1].content,
        attr.call_args.args[1],
        review._prompt(item, item.drafts),
    ):
        assert snapshot.prompt() in prompt
        assert unit in prompt
        assert "private" not in prompt and "inferred" not in prompt
        assert (
            "draft column" not in prompt
            and "draft term" not in prompt
            and "draft table" not in prompt
        )


def test_conflicting_approved_units_have_no_winning_revision(readings: None) -> None:
    _assertion("first", "approved_document", unit="Celsius", decimal_scale=0)
    _assertion("second", "approved_document", unit="Fahrenheit", decimal_scale=0)
    _assertion(
        "historical", "approved_document", unit="Kelvin", valid_until="2019-01-01"
    )
    snapshot = _read()
    assert snapshot.conflicts("Temperature") == ("unit",)
    assert not snapshot.conflicts(None)
    assert snapshot.fields["Temperature"]["approved_document"] == {"decimal_scale": 0}
    assert not any(
        label in snapshot.prompt() for label in ("Celsius", "Fahrenheit", "Kelvin")
    )


def test_certification_is_local_and_access_is_checked(readings: None) -> None:
    record_source_assertion(
        "t",
        column_id="c",
        origin="approved_document",
        source="manual",
        revision="1",
        properties=SourceProperties(format="integer"),
    )
    assert _read().fields["Temperature"]["approved_document"] == {"format": "integer"}
    store().query_write(
        s.catalog_column.update().values(
            description="Approved wording", description_certified=True
        )
    )
    assert _read().fields["Temperature"]["certified"] == {
        "description": "Approved wording"
    }
    for denied in (None, {"Temperature"}):
        assert not facts.load_definition_facts(
            "t", {}, None, pii_columns=denied
        ).prompt()
    store().query_write(s.tag.insert().values(id="restricted", name="PII"))
    store().query_write(
        s.tag_target.insert().values(id="tag", tag_id="restricted", schema_id="s")
    )
    assert not _read().prompt()


def test_wide_schema_prioritizes_requested_columns_stably() -> None:
    columns = {f"field_{i}": {"schema": {"description": "x" * 250}} for i in range(500)}
    snapshot = facts.DefinitionFacts({"name": "Meter"}, columns)
    prompt = snapshot.prompt(["field_499", "field_498"])
    assert len(prompt) <= facts._MAX_CHARS
    assert "field_499" in prompt and "field_498" in prompt and "field_497" not in prompt
    assert prompt == snapshot.prompt(["field_498", "field_499"])


def test_every_requested_binding_has_room_for_structured_facts() -> None:
    fields = {
        f"f_{n}": {
            "approved_document": {"unit": "kg", "description": "a" * 320},
            "schema": {"description": "b" * 320},
            "nullable": True,
        }
        for n in range(100)
    }
    facts_for_table = facts.DefinitionFacts({"name": "Mass"}, fields)
    requested = [f"f_{i}" for i in range(70, 94)]
    prompt = facts_for_table.prompt(requested)
    assert len(prompt) <= facts._MAX_CHARS
    assert all(f'"{key}":' in prompt for key in requested)
    assert prompt.count('"unit":"kg"') >= len(requested)
    assert prompt == facts_for_table.prompt(reversed(requested))


def test_equivalent_notation_and_complementary_descriptions_are_not_conflicts(
    readings: None,
) -> None:
    _assertion(
        "doc", "approved_document", unit="deg C", description="Room air temperature."
    )
    _assertion(
        "ddl", "schema", unit="Celsius", description="Air temperature in Celsius."
    )
    snapshot = _read()
    assert not snapshot.conflicts("Temperature")
    assert "Room air" in snapshot.prompt() and "in Celsius" in snapshot.prompt()
    assert facts._canonical("unit", "mW") != facts._canonical("unit", "MW")


def test_missing_source_access_withholds_sample_and_unverified_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        facts, "evidence_catalog", Mock(side_effect=RuntimeError("private"))
    )
    snapshot = _read()
    assert not snapshot.prompt()
    describe = Mock(return_value={})
    monkeypatch.setattr(deterministic, "describe_columns", describe)
    deterministic._describe_column_batch(
        [
            {
                "name": "Meter",
                "data_type": "text",
                "description": "private inferred text",
            }
        ],
        {"Meter": {"sample_values": ["private sample"]}},
        facts=snapshot,
    )
    assert "private" not in describe.call_args.args[1]


@pytest.mark.parametrize(
    ("method", "nullable", "expected"),
    [("declared", False, ("Device",)), ("declared", True, ()), ("inferred", False, ())],
)
def test_only_visible_outgoing_required_bindings_constrain_terms(
    readings, monkeypatch, method, nullable, expected
):
    table = {
        "id": "c",
        "name": "DeviceKey",
        "data_type": "INTEGER",
        "restricted": False,
        "schema_name": "plant",
        "table_name": "Readings",
        "pk": [],
        "is_nullable": nullable,
        "column_description": None,
        "table_description": None,
    }
    catalog = {
        "t": [table],
        "d": [dict(table, id="target", name="Id", table_name="Device")],
    }
    links = [
        dict(
            source_table_id="t",
            target_table_id="d",
            source_column="DeviceKey",
            target_column="Id",
            method=method,
        )
    ]
    monkeypatch.setattr(facts, "evidence_catalog", Mock(return_value=(catalog, links)))
    assert _read().required_references == expected
    catalog["d"][0]["restricted"] = True
    assert not _read().required_references
