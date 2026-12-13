# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Typed inputs for discovery. Every field binding is a catalog ID."""

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

Columns = Annotated[list[str], Field(min_length=1, max_length=12)]


class Request(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_min_length=1, str_strip_whitespace=True
    )


class Quality(Request):
    kind: Literal["quality"] = "quality"
    table: str


class Key(Request):
    kind: Literal["key"] = "key"
    table: str
    columns: Columns
    qualifiers: list[str] = Field(default_factory=list, max_length=5)
    segments: list[str] = Field(default_factory=list, max_length=2)
    role: Literal[
        "physical_load", "local_account", "event", "shared_entity", "candidate"
    ] = "candidate"


class Side(Request):
    table: str
    keys: Columns
    amount: str | None = None
    unit: str | None = None
    unit_column: str | None = None

    @model_validator(mode="after")
    def distinct(self) -> Side:
        if len(set(self.keys)) != len(self.keys):
            raise ValueError("Duplicate key member")
        if self.amount and not (self.unit or self.unit_column):
            raise ValueError("A measure needs its unit")
        return self


class Pair(Request):
    left: Side
    right: Side

    @model_validator(mode="after")
    def paired(self) -> Pair:
        if len(self.left.keys) != len(self.right.keys):
            raise ValueError("Expected ordered key pairs")
        return self


class Relationship(Pair):
    """Left is the child. Both directions are measured."""

    kind: Literal["relationship"] = "relationship"


class Overlap(Pair):
    kind: Literal["overlap"] = "overlap"
    left_payload: Columns
    right_payload: Columns


Check = Annotated[Quality | Key | Relationship | Overlap, Field(discriminator="kind")]
validate_check = TypeAdapter(Check).validate_python
