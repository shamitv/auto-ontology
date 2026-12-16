# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Review, publication and executable contracts for discovery-backed measures."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Conflict(Exception):
    """The reviewed version or its evidence has changed."""


Aggregation = Literal["sum", "avg", "min", "max", "count"]
Cardinality = Literal["one_to_one", "one_to_many"]
JoinPolicy = Literal["preaggregate", "prohibit", "allow"]
Population = Literal["all_parents", "matched"]
Identifier = Annotated[str, Field(min_length=1, max_length=256)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConstraintBinding(Model):
    id: str
    name: str


class ConstraintMeasure(ConstraintBinding):
    terms: list[ConstraintBinding]


class ConstraintCandidate(Model):
    comparison_id: str
    profile_id: str
    parent: ConstraintBinding
    child: ConstraintBinding
    parent_keys: list[str]
    child_keys: list[str]
    cardinality: Cardinality
    measures: list[ConstraintMeasure]
    columns: list[ConstraintBinding]


class RequestModel(Model):
    model_config = ConfigDict(str_strip_whitespace=True)


class ConstraintDraft(RequestModel):
    comparison_id: Identifier
    term_id: Identifier
    measure_id: Identifier
    unit: str = Field(min_length=1, max_length=64, pattern=r"^[^\x00-\x1f\x7f]+$")
    aggregations: list[Aggregation] = Field(min_length=1, max_length=5)
    join_policy: JoinPolicy
    population: Population
    issuer_column_id: Identifier | None = None
    issuer_value: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$"
    )
    date_column_id: Identifier | None = None
    unit_column_id: Identifier | None = None
    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode="after")
    def validate_conditions(self) -> Self:
        if len(set(self.aggregations)) != len(self.aggregations):
            raise ValueError("Duplicate aggregation")
        if (self.issuer_column_id is None) != (self.issuer_value is None):
            raise ValueError("Issuer column and value must be specified together")
        if bool(self.date_column_id) != bool(self.valid_from or self.valid_until):
            raise ValueError("A date condition requires a date column and a boundary")
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError("The end date is exclusive and must follow the start date")
        if self.join_policy == "prohibit" and self.population == "matched":
            raise ValueError("Matched rows require a permitted join")
        return self


class SqlConstraint(Model):
    id: str
    version: str
    parent_schema: str
    parent_table: str
    child_schema: str
    child_table: str
    measure: str
    unit: str
    parent_keys: list[str]
    child_keys: list[str]
    cardinality: Cardinality
    aggregations: list[Aggregation]
    join_policy: JoinPolicy
    population: Population
    issuer_column: str | None = None
    issuer_value: str | None = None
    date_column: str | None = None
    unit_column: str | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    blocked: bool = False
    term_id: str | None = None
    term_name: str | None = None
    event_column: str | None = None
    start_column: str | None = None
    end_column: str | None = None


class ConstraintPreview(Model):
    version: str
    rule: SqlConstraint


class ConstraintReview(RequestModel):
    draft: ConstraintDraft
    version: Identifier
    action: Literal["approve", "reject", "request_evidence"]
    rationale: str = Field(min_length=1, max_length=2000)


class ConstraintPublication(RequestModel):
    id: Identifier
    version: Identifier
    action: Literal["stage", "verify", "activate", "withdraw"]


class ConstraintEvent(Model):
    action: str
    at: datetime
    actor: str | None = None
    rationale: str | None = None


class ConstraintView(Model):
    id: str
    version: str
    comparison_id: str
    profile_id: str
    term: ConstraintBinding
    rule: SqlConstraint
    status: Literal[
        "approved",
        "rejected",
        "evidence_requested",
        "staged",
        "verified",
        "active",
        "suspended",
        "withdrawn",
        "superseded",
    ]
    reason: str | None = None
    updated_at: datetime
    history: list[ConstraintEvent]


class ConstraintList(Model):
    enabled: bool
    constraints: list[ConstraintView]
    candidates: list[ConstraintCandidate]
