# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Ordered source constraints and field-bound statements of meaning."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import select

from auto_ontology.catalog.segments import DimensionRole
from auto_ontology.catalog.store.schemas import _column_ids_by_name, _table_ids_by_name
from auto_ontology.dal.schema import (
    catalog_column,
    catalog_key_member as member,
    catalog_source_assertion as assertion,
)
from auto_ontology.dal.session import store


class TextSentinel(BaseModel):
    """A documented, nonblank literal. Preserve its exact spelling and padding."""

    model_config = ConfigDict(extra="forbid")
    value: str
    meaning: Literal["explicit_absence", "not_applicable", "unknown", "unresolved"]

    @field_validator("value")
    @classmethod
    def validate_literal(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("A sentinel must be a nonblank PostgreSQL text value")
        return value


class SourceProperties(BaseModel):
    """Only explicit assertions. A PostgreSQL PK alone implies no business role."""

    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, str_min_length=1
    )
    description: str | None = None
    # Declared storage notation, distinct from a format inferred by sampling.
    format: str | None = None
    grain: str | None = None
    unit: str | None = None
    currency: str | None = None
    decimal_scale: int | None = None
    time_zone: str | None = None
    date_role: str | None = None
    dimension_role: DimensionRole | None = None
    key_role: Literal["physical_load", "business", "shared_entity"] | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    retrospective_policy: str | None = None
    null_meaning: (
        Literal["unknown", "unresolved", "open_interval", "not_applicable"] | None
    ) = None
    blank_meaning: Literal["blank_field", "unknown", "not_applicable"] | None = None
    sentinel: TextSentinel | None = None


def record_source_assertion(
    table_id: str,
    *,
    column_id: str | None = None,
    origin: Literal["approved_document", "inference"],
    source: str,
    revision: str,
    properties: SourceProperties,
) -> str:
    """Append a revision without overwriting other evidence or ontology fields."""
    values = properties.model_dump(mode="json", exclude_none=True)
    if column_id is None and values.keys() & {
        "dimension_role",
        "null_meaning",
        "blank_meaning",
        "sentinel",
    }:
        raise ValueError("Field assertions require a column binding")
    if (
        not values
        or not source.strip()
        or not revision.strip()
        or origin not in ("approved_document", "inference")
    ):
        raise ValueError("Missing source, revision or assertion")
    if (
        properties.valid_from
        and properties.valid_until
        and properties.valid_from >= properties.valid_until
    ):
        raise ValueError("Invalid validity interval")
    if column_id is not None and not store().query_read(
        select(catalog_column.c.id).where(
            catalog_column.c.table_id == table_id, catalog_column.c.id == column_id
        )
    ):
        raise ValueError("Column does not belong to this table")
    return store().query_write(
        assertion.insert()
        .values(
            table_id=table_id,
            column_id=column_id,
            origin=origin,
            source=source,
            revision=revision,
            properties=values,
        )
        .returning(assertion.c.id)
    )[0]["id"]


def field_meanings(
    table_id: str, column_ids: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """Return only field-bound meanings, preserving conflicting revisions."""
    result: dict[str, list[dict[str, Any]]] = {}
    rows = store().query_read(
        select(assertion)
        .where(
            assertion.c.table_id == table_id,
            assertion.c.column_id.in_(column_ids),
            assertion.c.origin.in_(("approved_document", "inference")),
        )
        .order_by(assertion.c.id)
    )
    for row in rows:
        if row["properties"].keys() & {"null_meaning", "blank_meaning", "sentinel"}:
            result.setdefault(row["column_id"], []).append(row)
    return result


def _ddl_assertion(
    table_id: str, column_id: str | None, properties: dict[str, Any]
) -> dict[str, Any]:
    revision = hashlib.sha256(
        json.dumps(properties, sort_keys=True).encode()
    ).hexdigest()
    return dict(
        table_id=table_id,
        column_id=column_id,
        origin="schema",
        source="pg_catalog",
        revision=revision,
        properties=properties,
    )


def replace_schema_evidence(
    database: str,
    fields: pd.DataFrame,
    pks: pd.DataFrame,
    fks: pd.DataFrame,
) -> None:
    """Refresh only DDL in the same transaction as the legacy PKs and edges."""
    tables = _table_ids_by_name(database)
    columns = _column_ids_by_name(database)
    visible = set()
    assertions = []
    described = set()
    for row in fields.itertuples(index=False):
        key = (row.table_schema, row.table_name)
        binding = (*key, row.column_name)
        table_id = tables[key]
        visible.add(binding)
        if row.source_table_comment and table_id not in described:
            assertions.append(
                _ddl_assertion(
                    table_id, None, {"description": row.source_table_comment}
                )
            )
            described.add(table_id)
        assertions.append(
            _ddl_assertion(table_id, columns[binding], row.source_properties)
        )

    members = []
    for kind, frame in (("primary", pks), ("foreign", fks)):
        for (schema, name, constraint), group in frame.groupby(
            ["table_schema", "table_name", "constraint_name"], sort=False
        ):
            parts = []
            for row in group.itertuples(index=False):
                source = (schema, name, row.column_name)
                target = None
                if source not in visible:
                    break
                if kind == "foreign":
                    ref = (
                        row.referenced_schema,
                        row.referenced_table,
                        row.referenced_column,
                    )
                    if ref not in visible:
                        break
                    target = columns[ref]
                parts.append(
                    dict(
                        table_id=tables[(schema, name)],
                        constraint_name=constraint,
                        kind=kind,
                        ordinal_position=row.ordinal_position,
                        column_id=columns[source],
                        target_column_id=target,
                    )
                )
            else:
                # Never publish a subset of a composite key.
                members.extend(parts)

    store().query_write(member.delete().where(member.c.table_id.in_(tables.values())))
    store().query_write(
        assertion.delete().where(
            assertion.c.table_id.in_(tables.values()), assertion.c.origin == "schema"
        )
    )
    for table, rows in ((member, members), (assertion, assertions)):
        for start in range(0, len(rows), 1000):
            store().query_write(table.insert().values(rows[start : start + 1000]))
