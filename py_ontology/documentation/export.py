# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Export scoped canonical definitions, never draft evidence or sample arrays."""

from __future__ import annotations

import io
from typing import Any, Literal
import zipfile

import yaml

from auto_ontology.dal import concepts, documentation as docs
from auto_ontology.dal.session import write_transaction
from auto_ontology.server.model_interchange import service
from auto_ontology.server.model_interchange.schemas import (
    AutoOntologyModelDocument,
    ExportRequest,
)
from py_ontology.documentation import _import, _ossie

Row = dict[str, Any]
Format = Literal["native", "ossie"]


class ExportError(Exception):
    """A safe error for a documentation download."""


def _yaml(data: Row) -> bytes:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode()


def _issue(
    issues: list[Row],
    reason: str,
    *,
    destination: str = "all",
    objects: list[str] | None = None,
    remedy: str = "Review the catalog before sharing.",
    block: bool = False,
) -> None:
    issues.append(
        dict(
            severity="error" if block else "warning",
            destination=destination,
            objects=objects or [],
            reason=reason,
            remedy=remedy,
        )
    )


def _structure(scope: Row) -> Row:
    unique = []
    for table in scope["tables"]:
        ids = {c["name"]: c["id"] for c in table["columns"]}
        unique.extend(
            dict(table_id=table["id"], columns=[ids[name] for name in key])
            for key in table["unique_keys"]
        )
    return dict(version=1, unique_keys=unique, relationships=scope["relationships"])


def _scope_links(
    document: AutoOntologyModelDocument, scope: Row, issues: list[Row]
) -> None:
    layer = document.semantic_layer
    allowed = {
        pair
        for group in scope["relationships"]
        for pair in zip(group["child_ids"], group["parent_ids"], strict=True)
    }
    declared = document.data_layer.foreign_keys
    document.data_layer.foreign_keys = [
        key
        for key in declared
        if (key.source_column_id, key.target_column_id) in allowed
    ]
    if len(declared) != len(document.data_layer.foreign_keys):
        _issue(issues, "Inactive declared key pairs are omitted.")
    attrs = {a.id: a.column_id for t in layer.terms for a in t.columns_attributes}
    retained = [
        fk
        for fk in layer.semantic_fks
        if fk.use_in_join_paths
        and (fk.column_id, attrs.get(fk.column_attribute_id)) in allowed
    ]
    if len(retained) < len(layer.semantic_fks):
        _issue(issues, "Inactive or unverified semantic links are omitted.")
    layer.semantic_fks = retained
    for fk in retained:
        fk.rationale = None
        fk.vector_distance = None
        fk.containment = None
    physical = {
        (f.source_column_id, f.target_column_id)
        for f in document.data_layer.foreign_keys
    }
    active = {(f.column_id, attrs[f.column_attribute_id]) for f in retained}
    if allowed != physical | active:
        _issue(
            issues,
            "The catalog did not supply every active relationship.",
            block=True,
            remedy="Refresh the connection and its documentation.",
        )


def _snapshot(name: str) -> tuple[Row, list[Row]]:
    issues: list[Row] = []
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
        provenance["glossary"] = concepts.portable(scope)
    if scope["incomplete_schema"]:
        _issue(
            issues,
            "The catalog and source schema disagree.",
            objects=[name],
            block=True,
            remedy="Ingest the connection again and refresh documentation.",
        )
    provenance["structure"] = _structure(scope)
    provenance["source_revision"] = scope["fingerprint"]
    layer = document.semantic_layer
    if layer.custom_analyses or any(layer.sql_attributes.model_dump().values()):
        _issue(
            issues,
            "SQL attributes and custom analyses are omitted.",
            remedy="Use the full model export to transfer executable definitions.",
        )
    layer.custom_analyses.clear()
    layer.sql_attributes = type(layer.sql_attributes)()
    _scope_links(document, scope, issues)
    if document.data_layer.joins:
        _issue(issues, "The documentation export excludes custom join expressions.")
        document.data_layer.joins.clear()
    for term in layer.terms:
        term.generation_note = None
    if value["run"]["status"] == "partial":
        _issue(issues, "The documentation run is incomplete.")
    if any(p["stale"] for batch in value["tables"] for p in batch["proposals"]):
        _issue(
            issues, "Some proposals are stale. The export uses current catalog text."
        )
    if len(provenance["approvals"]) < len(tables) + sum(map(len, expected.values())):
        _issue(
            issues,
            "The catalog includes definitions without owner approval. Drafts and rule candidates are excluded.",
        )
    # Redact before any conversion. Ossie embeds a copy of the native document.
    data = document.model_dump(mode="python")
    for db in data["data_layer"]["databases"]:
        for schema in db["schemas"]:
            for table in schema["tables"]:
                for col in table["columns"]:
                    del col["sample_values"]
    data["semantic_layer"]["documentation"] = provenance
    provenance["revision"] = docs._digest(data)
    return data, issues


def _ossie_documents(native: Row, issues: list[Row]) -> _ossie.Documents:
    model = _ossie.project(native)
    ontology, mapping = _ossie.mappings(model)
    mapped = {
        m["concept"] for m in mapping["concept_mappings"] if m.get("object_mappings")
    }
    for item, dataset in zip(ontology["ontology"], model["datasets"], strict=True):
        if item["concept"] not in mapped:
            _issue(
                issues,
                "No supported object identity. The dataset and its fields remain available.",
                destination="ossie",
                objects=[dataset["source"]],
                remedy="Use native YAML or supply a verified identifying key.",
            )
    for concept in native["semantic_layer"]["documentation"]["glossary"]["concepts"]:
        for link in concept["links"]:
            target = ".".join(
                _ossie._quote(link[k])
                for k in ("schema", "table", "column")
                if link.get(k)
            )
            _issue(
                issues,
                f"The {link['role']} glossary link is available only in the embedded native document. Cortex drops this extension.",
                objects=[concept["name"], target],
                destination="ossie",
                remedy="Use the native YAML or reopen the ZIP with py-ontology.",
            )
    return model, ontology, mapping


def _render(native: Row, format: Format, issues: list[Row]) -> bytes:
    """Run the same serialization and readback checks for both entry points."""
    _import._check_structure(native, native["semantic_layer"]["documentation"])
    if format == "native":
        data = _yaml(native)
        if yaml.safe_load(data) != native:
            raise ExportError("The native file changed during serialization.")
        return data
    if format != "ossie":
        raise ExportError("Unknown documentation format.")
    documents = _ossie_documents(native, issues)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for filename, data in zip(service.OSSIE_EXPORT_FILES, documents, strict=True):
            archive.writestr(filename, _yaml(data))
    with zipfile.ZipFile(output) as archive:
        readback = tuple(
            yaml.safe_load(archive.read(key)) for key in service.OSSIE_EXPORT_FILES
        )
    model, ontology, mapping = readback
    _ossie.verify(native, model)
    if readback != documents or (ontology, mapping) != _ossie.mappings(model):
        raise ExportError("The Ossie mapping or ontology changed during serialization.")
    return output.getvalue()


def _checked(native: Row, format: Format, issues: list[Row]) -> bytes | None:
    if any(
        i["severity"] == "error" and i["destination"] in ("all", format) for i in issues
    ):
        return None
    try:
        return _render(native, format, issues)
    except Exception:
        _issue(
            issues,
            "The exported file failed structural validation.",
            destination=format,
            objects=[
                schema["database_name"]
                for db in native["data_layer"]["databases"]
                for schema in db["schemas"]
            ],
            block=True,
            remedy="Use the native YAML and review the source keys."
            if format == "ossie"
            else "Refresh the connection and documentation.",
        )
        return None


def _revision(native: Row) -> str:
    return native["semantic_layer"]["documentation"]["revision"]


def report(database_name: str) -> Row:
    native, issues = _snapshot(database_name)
    _checked(native, "native", issues)
    _checked(native, "ossie", issues)
    return dict(
        revision=_revision(native),
        issues=issues,
        warnings=[
            " ".join([i["reason"], ", ".join(i["objects"]), i["remedy"]]).strip()
            for i in issues
        ],
    )


def preflight(database_name: str) -> list[str]:
    return report(database_name)["warnings"]


def export(database_name: str, format: Format, *, revision: str | None = None) -> bytes:
    native, issues = _snapshot(database_name)
    if revision is not None and revision != _revision(native):
        raise docs.Conflict("The catalog changed. Refresh export preflight.")
    content = _checked(native, format, issues)
    if content is None:
        raise ExportError(next(i["reason"] for i in issues if i["severity"] == "error"))
    # The caller may have skipped preflight. Never release a file built against
    # superseded visibility rules, approval state, or source contents.
    if _revision(_snapshot(database_name)[0]) != _revision(native):
        raise docs.Conflict("The catalog changed. Refresh export preflight.")
    return content
