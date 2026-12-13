# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Public records for the profiling dashboard. Internal rows are never serialized."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Row = dict[str, Any]


class Snapshot(BaseModel):
    run_id: str
    mode: Literal["sampled", "full"]
    status: str
    snapshot_at: datetime | None
    requested_at: datetime
    metric_version: int
    row_count: int | None
    duplicate_row_count: int | None
    duplicate_unavailable_reason: str | None
    failure_category: str | None


class HistoryEntry(Snapshot):
    changes: Row | None = None


class Column(BaseModel):
    column_id: str
    name: str
    data_type: str
    non_null_count: int | None = None
    null_count: int | None = None
    blank_count: int | None = None
    missing_count: int | None = None
    missing_percentage: float | None = None
    distinct_count: int | None = None
    distinct_ratio: float | None = None
    empty_count: int | None = None
    whitespace_count: int | None = None
    populated_count: int | None = None
    repeated_count: int | None = None
    statistics: Row = Field(default_factory=dict)
    unavailable: dict[str, str] = Field(default_factory=dict)
    withheld: bool = False


class NamedItem(BaseModel):
    id: str
    name: str


class Finding(BaseModel):
    id: str
    kind: str
    run_id: str
    profile_id: str
    status: str
    snapshot_at: datetime | None
    tables: list[NamedItem]
    observations: Row
    failure_category: str | None


class TableProfile(BaseModel):
    table_id: str
    table_name: str
    unavailable_reason: str | None = None
    profile: Snapshot | None = None
    latest_attempt: Snapshot | None = None
    columns: list[Column] = Field(default_factory=list)
    segments: list[Row] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


class Hypothesis(BaseModel):
    id: str
    run_id: str
    profile_id: str
    comparison_id: str
    snapshot_at: datetime
    kind: str
    verdict: str
    origin: str
    formula: Row
    limitation: str | None
    tables: list[NamedItem]
    review_action: str | None
    publication_status: str | None
    current: bool


class Evidence(Hypothesis):
    version: str
    evidence: Row
    alternatives: list[Hypothesis]
    terms: list[NamedItem]
    reviews: list[Row]
    definitions: list[Row]


Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Binding(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, str_min_length=1
    )
    term_id: str
    question: str = Field(max_length=512)
    aliases: list[str] = Field(default_factory=list, max_length=16)
    version: Hash


class DefinitionPreview(BaseModel):
    definition_hash: Hash
    contract: Row


class ReviewRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, str_min_length=1
    )
    version: Hash
    action: Literal["approve", "reject", "request_evidence"]
    rationale: str = Field(max_length=4000)
    binding: Binding | None = None
    definition_hash: Hash | None = None

    @model_validator(mode="after")
    def binding_for_approval(self) -> ReviewRequest:
        if self.action == "approve":
            if not self.binding or not self.definition_hash:
                raise ValueError("Approvals require a previewed definition")
        elif self.binding is not None or self.definition_hash is not None:
            raise ValueError("Only approvals can bind a definition")
        return self


class ReviewReceipt(BaseModel):
    id: str
    definition_id: str | None
    definition_hash: str | None
