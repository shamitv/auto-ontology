# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Admin publication of reviewed calculations through the authenticated gateway."""

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from auto_ontology.ingestion_service.discovery import publication
from auto_ontology.server.identity import resolve_internal_user
from auto_ontology.server.users.postgres_dal import is_admin

router = APIRouter(prefix="/governed_definitions/publications")


class StageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    definition_id: str = Field(min_length=1)
    definition_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class PublicationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["verify", "activate"]
    month: date | None = None


class PublicationReceipt(BaseModel):
    id: str
    definition_id: str
    review_id: str
    definition_hash: str
    sql_hash: str
    status: Literal["staged", "verified", "failed", "revoked"]
    receipt: dict[str, Any] | None
    failure_category: str | None
    created_at: datetime
    verified_at: datetime | None


def _actor(request: Request) -> str:
    actor = resolve_internal_user(request, required=True)
    if not actor or not is_admin(actor):
        raise HTTPException(403, "Analysis management required")
    return actor


def _result(operation: Any, *args: Any, **kwargs: Any) -> PublicationReceipt:
    try:
        return PublicationReceipt.model_validate(operation(*args, **kwargs))
    except LookupError:
        raise HTTPException(404, "Publication or definition unavailable") from None
    except ValueError:
        raise HTTPException(
            409, "Publication state, scope or verification failed"
        ) from None
    except Exception:
        raise HTTPException(503, "Publication unavailable") from None


@router.post("", status_code=201)
def stage(body: StageRequest, request: Request) -> PublicationReceipt:
    """Stage the exact reviewed definition privately for verification."""
    return _result(
        publication.stage_definition, **body.model_dump(), actor=_actor(request)
    )


@router.get("/{publication_id}")
def read(publication_id: str, request: Request) -> PublicationReceipt:
    """Read a publication receipt without returning source values."""
    _actor(request)
    return _result(publication.read_publication, publication_id)


@router.post("/{publication_id}")
def transition(
    publication_id: str, body: PublicationAction, request: Request
) -> PublicationReceipt:
    """Verify the staged calculation or activate a previously verified version."""
    actor = _actor(request)
    if body.action == "verify":
        return _result(
            publication.verify_publication,
            publication_id,
            actor=actor,
            month=body.month,
        )
    if body.month is not None:
        raise HTTPException(422, "Only verification accepts a probe month")
    return _result(publication.activate_publication, publication_id, actor=actor)


@router.delete("/{publication_id}")
def withdraw(publication_id: str, request: Request) -> PublicationReceipt:
    """Withdraw this version from reuse and keep its review history."""
    return _result(
        publication.withdraw_publication, publication_id, actor=_actor(request)
    )
