# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Administrator-only review of relationships in an installed instance."""

from contextlib import closing
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from auto_ontology.dal import relationship_reviews as reviews
from auto_ontology.dal.scope_lock import share_scope
from py_ontology import _runtime

router = APIRouter(prefix="/semantic-compilation")
Action = Literal["approve", "reject"]


class RelationshipCandidate(BaseModel):
    attribute_id: str
    schema_name: str | None
    table_name: str
    column_name: str
    non_null: int | None
    matched: int | None
    joined: int | None
    distinct_values: int | None
    unique: bool | None
    reason: str
    status: Literal["pending", "approved", "rejected", "superseded"]
    can_approve: bool = False


class RelationshipDecision(BaseModel):
    actor: str
    at: datetime
    action: Action
    candidate: RelationshipCandidate


class RelationshipReview(BaseModel):
    child_id: str
    schema_name: str
    table_name: str
    column_name: str
    version: str
    observed_at: datetime
    candidates: list[RelationshipCandidate]
    history: list[RelationshipDecision]


class RelationshipReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    database_name: str
    child_id: str
    attribute_id: str
    version: str
    action: Action


@router.get("/relationship-reviews", response_model=list[RelationshipReview])
def list_relationship_reviews(database_name: str) -> list[dict[str, Any]]:
    """List competing parents and their measured evidence for one source."""
    return reviews.list_reviews(database_name)


def _recheck(body: RelationshipReviewRequest) -> list[dict[str, Any]]:
    from auto_ontology.semantic.local_relationships import recheck

    source = _runtime.source_for(body.database_name)
    if source is None or not source.url.startswith("sqlite://"):
        raise HTTPException(409, "The source is unavailable. Refresh the review queue.")
    try:
        with closing(source.open()) as connector:
            evidence = recheck(body.database_name, body.child_id, connector)
    except Exception:
        # Driver errors can include connection details and source values.
        raise HTTPException(
            503, "Could not verify the source. Retry the review."
        ) from None
    if source != _runtime.source_for(body.database_name):
        raise HTTPException(409, "The source changed. Refresh the review queue.")
    return evidence


@router.post("/relationship-reviews")
def decide_relationship(
    request: Request, body: RelationshipReviewRequest
) -> dict[str, bool]:
    """Recheck the comparison before accepting an administrator's decision."""
    try:
        with share_scope(body.database_name):
            reviews.decide(
                body.database_name,
                body.child_id,
                body.attribute_id,
                version=body.version,
                actor=request.state.user_id,
                action=body.action,
                recheck=lambda: _recheck(body),
            )
    except reviews.Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    return {"saved": True}
