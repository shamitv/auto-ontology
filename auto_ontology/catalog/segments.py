# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Explicit, catalog-bound requests for within-snapshot breakdowns."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store


DimensionRole = Literal[
    "source",
    "period",
    "entity",
    "business_key",
    "location",
    "channel",
    "transaction_type",
    "currency",
    "unit",
]
UNIT_ROLES = {"currency", "unit"}
UNIT_NAMES = {
    "currency",
    "currency_code",
    "unit",
    "unit_code",
    "unit_of_measure",
    "uom",
}


class SegmentRequest(BaseModel):
    """Individual breakdowns plus a combined one for a referenced question."""

    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, str_min_length=1
    )
    table_id: str
    measure_id: str
    dimension_ids: list[str] = Field(min_length=1, max_length=9)
    period_grain: Literal["day", "month", "year"] = "month"
    question_ref: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def distinct_fields(self) -> SegmentRequest:
        if len(set([self.measure_id, *self.dimension_ids])) != 1 + len(
            self.dimension_ids
        ):
            raise ValueError("Segment columns must be distinct")
        return self


@dataclass(frozen=True)
class Dimension:
    role: DimensionRole
    assertion_id: str
    date_role: str | None


def approved_dimensions(table_id: str) -> dict[str, Dimension]:
    """Ignore proposed roles. Do not silently choose between conflicting approvals."""
    a = s.catalog_source_assertion
    rows = store().query_read(
        select(a.c.id, a.c.column_id, a.c.properties)
        .where(
            a.c.table_id == table_id,
            a.c.origin == "approved_document",
            a.c.column_id.is_not(None),
            a.c.properties.has_key("dimension_role"),
        )
        .order_by(a.c.id)
    )
    result: dict[str, Dimension] = {}
    for row in rows:
        props = row["properties"]
        column_id = row["column_id"]
        dimension = Dimension(
            props["dimension_role"], row["id"], props.get("date_role")
        )
        if existing := result.get(column_id):
            if (
                existing.role != dimension.role
                or existing.date_role != dimension.date_role
            ):
                raise ValueError("Ambiguous dimension")
        result[column_id] = dimension
    return result


def validate_bindings(
    request: SegmentRequest, eligible: set[str], dimensions: dict[str, Dimension]
) -> None:
    if (
        request.measure_id not in eligible
        or not set(request.dimension_ids) <= eligible & dimensions.keys()
    ):
        raise ValueError(
            "Segments require eligible fields and approved dimensions from one table"
        )
    if sum(dimensions[c].role == "period" for c in request.dimension_ids) > 1:
        raise ValueError("Use one time basis per question")
    if (
        request.measure_id in dimensions
        and dimensions[request.measure_id].role in UNIT_ROLES
    ):
        raise ValueError("A unit cannot also be a measure")


def validate_requests(table_ids: list[str], requests: list[SegmentRequest]) -> None:
    for table_id in {r.table_id for r in requests}:
        selected = [r for r in requests if r.table_id == table_id]
        if table_id not in table_ids or len(selected) > 4:
            raise ValueError(
                "Select the table and request at most four measures per table"
            )
        columns = store().query_read(
            select(s.catalog_column.c.id).where(s.catalog_column.c.table_id == table_id)
        )
        dimensions = approved_dimensions(table_id)
        for request in selected:
            validate_bindings(request, {c["id"] for c in columns}, dimensions)
