# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Validate documentation artifacts before the standalone model import transaction."""

from __future__ import annotations

from typing import Any

from auto_ontology._vendor.ossie.native_converter import _native_snapshot
from auto_ontology.dal import documentation as docs
from py_ontology.documentation import _ossie

Row = dict[str, Any]


def _check_structure(native: Row, marker: Row) -> None:
    from auto_ontology.dal.concepts import validate_glossary

    version = marker["revision"]
    clean = dict(native)
    layer = clean["semantic_layer"]
    clean["semantic_layer"] = dict(
        layer, documentation={k: v for k, v in marker.items() if k != "revision"}
    )
    structure = marker["structure"]
    if (
        structure["version"] != 1
        or marker["glossary"]["version"] != 1
        or docs._digest(clean) != version
    ):
        raise ValueError("Inconsistent documentation revision.")
    # A digest detects edits. It never grants trust, ownership or permissions.
    if (
        layer["custom_analyses"]
        or any(layer["sql_attributes"].values())
        or native["data_layer"]["joins"]
    ):
        raise ValueError("Executable content in a documentation file.")
    tables = _ossie._tables(native)
    owners = {}
    for table in tables.values():
        names = {c["name"] for c in table["columns"]}
        if (
            len(names) != len(table["columns"])
            or len(set(table["pk"])) != len(table["pk"])
            or not names.issuperset(table["pk"])
        ):
            raise ValueError("Inconsistent primary key or field names.")
        for col in table["columns"]:
            if col["id"] in owners or "sample_values" in col:
                raise ValueError("Invalid documentation field.")
            owners[col["id"]] = table["id"]
    for key in structure["unique_keys"]:
        if (
            not key["columns"]
            or len(set(key["columns"])) != len(key["columns"])
            or any(owners[c] != key["table_id"] for c in key["columns"])
        ):
            raise ValueError("Invalid unique key.")
    pairs = set()
    for link in structure["relationships"]:
        child, parent = link["child_ids"], link["parent_ids"]
        for side in (child, parent):
            if len({owners[i] for i in side}) != 1 or len(set(side)) != len(side):
                raise ValueError("Invalid relationship members.")
        pairs.update(zip(child, parent, strict=True))
    attrs = {
        a["id"]: a["column_id"] for t in layer["terms"] for a in t["columns_attributes"]
    }
    declared = {
        (r["source_column_id"], r["target_column_id"])
        for r in native["data_layer"]["foreign_keys"]
    }
    active = {
        (r["column_id"], attrs[r["column_attribute_id"]])
        for r in layer["semantic_fks"]
        if r["use_in_join_paths"]
    }
    if pairs != declared | active:
        raise ValueError("Inconsistent documentation relationships.")
    validate_glossary(marker["glossary"], native)


def inspect_local(
    payload: Row, *, ossie: bool, archive: bool
) -> tuple[Row | None, Row | None, bool]:
    """Return a validated native payload, metadata and whether replacement is safe.

    Only an unambiguous full model can request replacement. A stripped ZIP
    cannot be verified. Standalone semantic model files and sparse native
    files without a marker are limited to merging.
    """
    try:
        native = _native_snapshot(payload) if ossie else payload
        if native is None:
            if archive:
                raise ValueError("The ZIP has no native snapshot.")
            return None, None, False
        layer = native.get("semantic_layer", {})
        if "documentation" not in layer:
            columns = [
                c
                for db in native.get("data_layer", {}).get("databases", [])
                for s in db["schemas"]
                for t in s["tables"]
                for c in t["columns"]
            ]
            full = bool(columns) and all("sample_values" in col for col in columns)
            if archive and not full:
                raise ValueError("Missing documentation marker.")
            return None, None, full
        marker = layer["documentation"]
        if marker["version"] != 1 or not isinstance(marker["approvals"], list):
            raise ValueError("Invalid documentation metadata.")
        if not marker.keys() & {"structure", "glossary", "revision", "source_revision"}:
            # Pre-manifest downloads use the original conversion path.
            return None, marker, False
        _check_structure(native, marker)
        if ossie:
            _ossie.verify(native, payload)
        return native, marker, False
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        raise ValueError(
            "The documentation file is incomplete or inconsistent."
        ) from None
