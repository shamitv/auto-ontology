# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Typed inputs for discovery. Every field binding is a catalog ID."""

from __future__ import annotations

from typing import Annotated, Literal
from datetime import date
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

Columns = Annotated[list[str], Field(min_length=1, max_length=12)]


class Request(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_min_length=1,
        str_strip_whitespace=True,
        revalidate_instances="always",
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
        if self.unit and self.unit_column:
            raise ValueError("Choose either a fixed unit or a unit binding")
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


class Reconcile(Pair):
    """Compare independent totals after aggregating each side to its key."""

    kind: Literal["reconcile"] = "reconcile"
    right_deduction: str | None = None
    reverse_right: bool = False
    left_date: str | None = None
    right_date: str | None = None
    subtract: Side | None = None
    time_basis: Literal[
        "transaction", "posting", "settlement", "effective", "trading", "arrival"
    ] = "transaction"


class Allocation(Reconcile):
    """Locate two missing line discounts with a known basket settlement."""

    kind: Literal["allocation"] = "allocation"
    discount: str
    line_id: str
    constraint_ref: str


class History(Reconcile):
    """Compare gross and discounted readings by issuer and local trading day."""

    kind: Literal["history"] = "history"
    adjustment: str
    issuer: str
    day: str


class Effective(Pair):
    kind: Literal["effective"] = "effective"
    event_time: str
    start: str
    end: str
    time_basis: Literal["instant", "utc_day", "local_day"] = "instant"
    observed: str | None = None
    expected: str | None = None


class Calendar(Pair):
    """Left supplies the active intervals for a documented daily feed."""

    kind: Literal["calendar"] = "calendar"
    feed_start: str
    feed_end: str | None = None
    day: str
    since: date
    through: date
    cadence_ref: str


class Replay(Pair):
    kind: Literal["replay"] = "replay"
    stream: Columns
    sequence: str
    arrived_at: str


class Promotion(Pair):
    kind: Literal["promotion"] = "promotion"
    code: str
    explicit_none: str


class Inventory(Pair):
    """Closing observations and signed movements at the same location and SKU."""

    kind: Literal["inventory"] = "inventory"
    close_day: str
    movement_time: str
    zone: str
    # Optional translation of the final movement key, e.g. lot to SKU.
    mapping: Side | None = None
    mapped_id: str | None = None


Operation = Literal["sum", "latest", "first", "maximum"]


class Experiment(Pair):
    """Left contains logical updates, right is independent receiving evidence.

    Population records define completion independently of the measured updates.
    The open population selects the issuer to test, never the winning formula.
    """

    kind: Literal["experiment"] = "experiment"
    population: Side
    status: str
    completed: str
    target_status: str
    issuer: str
    sequence: str
    message: Columns
    independence_ref: str
    alternatives: list[Operation] = Field(
        default_factory=lambda: ["sum", "latest"], max_length=4
    )
    event_date: str | None = None
    cohort: Literal["all", "target_month"] = "all"
    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode="after")
    def validate_inputs(self) -> Experiment:
        if len({self.left.table, self.right.table, self.population.table}) != 3:
            raise ValueError("Independent sources required")
        if (
            len(self.population.keys) != len(self.left.keys)
            or self.completed == self.target_status
        ):
            raise ValueError("Invalid grain or completion predicate")
        if (
            not self.left.amount
            or not self.right.amount
            or not self.left.unit
            or self.left.unit != self.right.unit
        ):
            raise ValueError("Declare the same unit for predictions and controls")
        if self.left.unit_column or self.right.unit_column:
            raise ValueError("Experiments require a single documented unit")
        if (
            len(set(self.alternatives)) != len(self.alternatives)
            or len(self.alternatives) == 1
        ):
            raise ValueError("Expected distinct competing alternatives")
        if (
            self.valid_from or self.valid_until or self.cohort != "all"
        ) and not self.event_date:
            raise ValueError("Effective window needs an event date")
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError("Invalid validity window")
        return self


Check = Annotated[
    Quality
    | Key
    | Relationship
    | Overlap
    | History
    | Reconcile
    | Effective
    | Calendar
    | Replay
    | Promotion
    | Inventory
    | Allocation
    | Experiment,
    Field(discriminator="kind"),
]
validate_check = TypeAdapter(Check).validate_python
