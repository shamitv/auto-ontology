# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Export scoped canonical definitions, never draft evidence or sample arrays."""

from __future__ import annotations

import io
from typing import Any, Literal
import zipfile

import yaml

from auto_ontology._vendor.ossie import convert_auto_ontology_to_ossie
from auto_ontology._vendor.ossie.ontology import build_ontology_documents
from auto_ontology.dal import documentation as docs
from auto_ontology.dal.session import write_transaction
from auto_ontology.server.model_interchange import service
from auto_ontology.server.model_interchange.schemas import (
    AutoOntologyModelDocument,
    ExportRequest,
)

Row = dict[str, Any]


class ExportError(Exception):
    """A safe error for a documentation download."""


def _yaml(data: Row) -> bytes:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode()


def _portable(document: AutoOntologyModelDocument) -> Row:
    # Redact before conversion. Ossie embeds a copy of the input model in
    # nonportable_extensions, even if the fields have no sample property.
    data = document.model_dump(mode="python")
    for db in data["data_layer"]["databases"]:
        for schema in db["schemas"]:
            for table in schema["tables"]:
                for col in table["columns"]:
                    del col["sample_values"]
    return data


def _snapshot(name: str) -> tuple[AutoOntologyModelDocument, Row, list[str]]:
    with write_transaction():
        value = docs.read(name)
        if not value["run"] or value["run"]["status"] not in ("complete", "partial"):
            raise docs.Conflict("Finish or refresh documentation before exporting.")
        scope = docs.catalog(name)
        document = service._export_document(
            ExportRequest(databases=[scope["database_id"]])
        )
        tables = {t["id"]: t for t in scope["tables"]}
        actual = {
            t.id: {c.id for c in t.columns}
            for d in document.data_layer.databases
            for sch in d.schemas
            for t in sch.tables
        }
        expected = {t["id"]: {c["id"] for c in t["columns"]} for t in tables.values()}
        if not expected or expected != actual:
            raise docs.Conflict(
                "The export includes restricted or unavailable bindings."
            )
        provenance = docs.portable_provenance(scope, value)
    warnings = []
    layer = document.semantic_layer
    if layer.custom_analyses or any(layer.sql_attributes.model_dump().values()):
        warnings.append(
            "SQL attributes and custom analyses are omitted. Use the full model export to transfer executable definitions."
        )
    layer.custom_analyses.clear()
    layer.sql_attributes = type(layer.sql_attributes)()
    allowed = {(e["child_id"], e["parent_id"]) for e in scope["links"]}
    declared = document.data_layer.foreign_keys
    document.data_layer.foreign_keys = [
        key
        for key in declared
        if (key.source_column_id, key.target_column_id) in allowed
    ]
    if len(declared) != len(document.data_layer.foreign_keys):
        warnings.append("Inactive or unsupported declared key pairs are omitted.")
    attrs = {a.id: a.column_id for t in layer.terms for a in t.columns_attributes}
    retained = [
        fk
        for fk in layer.semantic_fks
        if fk.use_in_join_paths
        and (fk.column_id, attrs.get(fk.column_attribute_id)) in allowed
    ]
    if len(retained) < len(layer.semantic_fks):
        warnings.append("Inactive or unverified semantic links are omitted.")
    layer.semantic_fks = retained
    for fk in retained:
        fk.rationale = None
        fk.vector_distance = None
        fk.containment = None
    if document.data_layer.joins:
        warnings.append("The documentation export excludes custom join expressions.")
        document.data_layer.joins.clear()
    for term in layer.terms:
        term.generation_note = None
        if len(term.represents) > 1:
            warnings.append(
                f"Ossie narrows {term.name} to one of its {len(term.represents)} tables. Other fields and links may be lost."
            )
    if value["run"]["status"] == "partial":
        warnings.append("The documentation run is incomplete.")
    if any(p["stale"] for batch in value["tables"] for p in batch["proposals"]):
        warnings.append(
            "Some proposals are stale. The export uses current catalog text."
        )
    if len(provenance["approvals"]) < len(tables) + sum(map(len, expected.values())):
        warnings.append(
            "The catalog includes definitions without owner approval. Drafts and rule candidates are excluded."
        )
    return document, provenance, warnings


def _ossie(
    document: AutoOntologyModelDocument, warnings: list[str]
) -> tuple[Row, Row, Row]:
    projected = service._project_terms_onto_one_table(document)
    source = _portable(projected)
    source["semantic_layer"]["documentation"] = {"version": 1, "approvals": []}
    model = yaml.safe_load(convert_auto_ontology_to_ossie(_yaml(source).decode()))
    tables = {
        ".".join([sch.database_name, sch.name, t.name]): t
        for db in document.data_layer.databases
        for sch in db.schemas
        for t in sch.tables
    }
    fields = {(path, c.name): c for path, t in tables.items() for c in t.columns}
    covered = set()
    endpoints = {}
    for dataset in model["datasets"]:
        path = dataset["source"]
        if path not in tables:
            raise ExportError("Cannot resolve the converted source.")
        for field in dataset.get("fields", []):
            # Computed fields were excluded above. Expressions in this projection
            # are exactly the physical column names emitted by the converter.
            column = field["expression"]["nonportable_dialects"][0]["expression"]
            key = (path, column)
            if key not in fields:
                raise ExportError("Cannot resolve a converted field.")
            covered.add(key)
            endpoints[dataset["name"], field["name"]] = fields[key].id
            if not field.get("description") and fields[key].description:
                field["description"] = fields[key].description
    missing = sorted(fields.keys() - covered)
    if missing:
        examples = ", ".join(f"{t}.{c}" for t, c in missing[:5])
        warnings.append(
            f"Ossie omits {len(missing)} physical fields including {examples}."
        )
    attr = {
        a.id: a.column_id
        for t in document.semantic_layer.terms
        for a in t.columns_attributes
    }
    expected = {
        (e.column_id, attr[e.column_attribute_id])
        for e in document.semantic_layer.semantic_fks
    }
    expected.update(
        (e.source_column_id, e.target_column_id)
        for e in document.data_layer.foreign_keys
    )
    actual = {
        (endpoints[r["from"], left], endpoints[r["to"], right])
        for r in model.get("relationships", [])
        for left, right in zip(r["from_columns"], r["to_columns"], strict=True)
    }
    if expected - actual:
        warnings.append(
            f"Ossie omits or reverses {len(expected - actual)} directed key pairs."
        )
    model_name, ontology_name, _ = service.OSSIE_EXPORT_FILES
    ontology, mapping = build_ontology_documents(
        model, semantic_model_iri="./" + model_name, ontology_iri="./" + ontology_name
    )
    mapped = {m["concept"] for m in mapping["concept_mappings"]}
    unmapped = [
        c["concept"] for c in ontology["ontology"] if c["concept"] not in mapped
    ]
    if unmapped:
        warnings.append("Ossie has no object mapping for " + ", ".join(unmapped) + ".")
    return model, ontology, mapping


def preflight(database_name: str) -> list[str]:
    """Run the same projection as the download, including mapping omissions."""
    document, _, warnings = _snapshot(database_name)
    try:
        _ossie(document, warnings)
    except Exception:
        warnings.append(
            "This model cannot be expressed in Apache Ossie. Use the native YAML."
        )
    return warnings


def export(database_name: str, format: Literal["native", "ossie"]) -> bytes:
    document, provenance, warnings = _snapshot(database_name)
    if format == "native":
        data = _portable(document)
        data["semantic_layer"]["documentation"] = provenance
        return _yaml(data)
    if format != "ossie":
        raise ExportError("Unknown documentation format.")
    try:
        bundle = _ossie(document, warnings)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for filename, data in zip(service.OSSIE_EXPORT_FILES, bundle, strict=True):
                archive.writestr(filename, _yaml(data))
        return output.getvalue()
    except Exception:
        raise ExportError("Cannot express this model as Apache Ossie.") from None
