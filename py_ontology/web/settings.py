# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""SQLite-backed configuration, prompts and acronyms."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError

from auto_ontology.dal.application import acronyms, prompts
from auto_ontology.dal.application import configurations as config
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.infra import feature_flags as flags
from py_ontology.web import responses as out
from py_ontology.web.signin import Input

router = APIRouter()


class Toggle(Input):
    enabled: bool


class Feature(Toggle):
    key: str


class Timeout(Input):
    seconds: int = Field(
        ge=flags.MIN_SQL_QUERY_TIMEOUT_SECONDS, le=flags.MAX_SQL_QUERY_TIMEOUT_SECONDS
    )


def save(key: str, value: str) -> None:
    store().query_write(
        insert(config)
        .values(key=key, value=value)
        .on_conflict_do_update(
            index_elements=[config.c.key],
            set_={"value": value, "updated_at": datetime.now(UTC)},
        )
    )


def set_flag(key: str, enabled: bool) -> None:
    if key not in flags.load_registry():
        raise HTTPException(400, "Unknown feature flag")
    if key == flags.APP_CONVERSATION_ENABLED_KEY and enabled:
        raise HTTPException(
            400, "App chat memory requires the server ingestion service"
        )
    if key == flags.SLACK_CONVERSATION_ENABLED_KEY and enabled:
        raise HTTPException(400, "Slack sync requires the server ingestion service")
    with write_transaction():
        save(key, "true" if enabled else "false")
        if key == "semantic_compilation_enabled":
            # Coalesce wakeups until the local compilation worker claims them.
            if enabled:
                save("pending_semantic_compile", datetime.now(UTC).isoformat())
            else:
                store().query_write(
                    config.delete().where(config.c.key == "pending_semantic_compile")
                )


def _apply(request: Request, key: str, enabled: bool) -> None:
    if key == "semantic_compilation_enabled":
        from py_ontology._jobs import changing

        with changing(request):
            set_flag(key, enabled)
    else:
        set_flag(key, enabled)


def _toggle(path: str, key: str) -> None:
    @router.get("/configurations/" + path)
    def read() -> dict[str, bool]:
        return {"enabled": flags.is_flag_enabled(key)}

    @router.put("/configurations/" + path)
    def update(request: Request, body: Toggle) -> dict[str, bool]:
        _apply(request, key, body.enabled)
        return {"enabled": body.enabled}


for feature in (
    "distinct-value-probing",
    "pii-detection",
    "semantic-compilation",
    "visualization",
):
    _toggle(feature, feature.replace("-", "_") + "_enabled")


@router.get("/configurations/feature-flags")
def all_flags() -> dict[str, list[Feature]]:
    return {
        "flags": [
            Feature(key=k, enabled=flags.is_flag_enabled(k))
            for k in flags.load_registry()
        ]
    }


@router.put("/configurations/feature-flags")
def set_feature(request: Request, body: Feature) -> Feature:
    _apply(request, body.key, body.enabled)
    return body


@router.get("/configurations/sql-query-timeout")
def get_timeout() -> Timeout:
    return Timeout(seconds=flags.get_sql_query_timeout_seconds())


@router.put("/configurations/sql-query-timeout")
def set_timeout(body: Timeout) -> Timeout:
    save(flags.SQL_QUERY_TIMEOUT_SECONDS_KEY, str(body.seconds))
    return body


class Acronym(Input):
    name: str = Field(min_length=1, max_length=256, pattern=r"\S")
    description: str = ""


class AcronymPatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=256, pattern=r"\S")
    description: str | None = None


class Prompt(Input):
    content: str = ""


def _one(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        raise HTTPException(404, "Record not found")
    return rows[0]


def _acronym(stmt: Any) -> dict[str, Any]:
    try:
        return _one(store().query_write(stmt.returning(acronyms)))
    except IntegrityError:
        raise HTTPException(409, "Acronym already exists") from None


@router.get("/acronyms", response_model=list[out.Acronym] | dict[str, bool])
def list_acronyms(name: str | None = None) -> list[dict[str, Any]] | dict[str, bool]:
    if name and name.strip():
        return {
            "exists": bool(
                store().query_read(
                    select(acronyms.c.id).where(acronyms.c.name == name.strip())
                )
            )
        }
    return store().query_read(
        select(acronyms).order_by(acronyms.c.created_at.desc(), acronyms.c.id)
    )


@router.post("/acronyms", status_code=201, response_model=out.Acronym)
def create_acronym(body: Acronym) -> dict[str, Any]:
    return _acronym(acronyms.insert().values(**body.model_dump()))


@router.patch("/acronyms/{id}", response_model=out.Acronym)
def update_acronym(id: str, body: AcronymPatch) -> dict[str, Any]:
    return _acronym(
        acronyms.update()
        .where(acronyms.c.id == id)
        .values(**body.model_dump(exclude_none=True), updated_at=datetime.now(UTC))
    )


@router.delete("/acronyms/{id}", status_code=204)
def delete_acronym(id: str) -> Response:
    store().query_write(acronyms.delete().where(acronyms.c.id == id))
    return Response(status_code=204)


@router.get("/custom-prompts", response_model=list[out.Prompt])
def list_prompts() -> list[dict[str, Any]]:
    return store().query_read(select(prompts).order_by(prompts.c.id))


@router.post("/custom-prompts", status_code=201, response_model=out.Prompt)
def create_prompt(body: Prompt) -> dict[str, Any]:
    return _one(
        store().query_write(
            prompts.insert().values(content=body.content).returning(prompts)
        )
    )


@router.get("/custom-prompts/{id}", response_model=out.Prompt)
def get_prompt(id: str) -> dict[str, Any]:
    return _one(store().query_read(select(prompts).where(prompts.c.id == id)))


@router.patch("/custom-prompts/{id}", response_model=out.Prompt)
def update_prompt(id: str, body: Prompt) -> dict[str, Any]:
    if "content" not in body.model_fields_set:
        raise HTTPException(400, "Provide content")
    return _one(
        store().query_write(
            prompts.update()
            .where(prompts.c.id == id)
            .values(content=body.content)
            .returning(prompts)
        )
    )


@router.delete("/custom-prompts/{id}", status_code=204)
def delete_prompt(id: str) -> Response:
    store().query_write(prompts.delete().where(prompts.c.id == id))
    return Response(status_code=204)
