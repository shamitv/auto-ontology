# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Test only explicit targets. Publish a validated model revision after probing."""

from dataclasses import asdict
import json
import math
from threading import Lock
from typing import get_args, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
import httpx
from pydantic import BaseModel, Field

from auto_ontology.vdb import runtime
from auto_ontology.vdb.profile import normalize
from py_ontology import _secrets
from py_ontology._runtime import effective
from py_ontology.config import ModelEndpoint, Settings, Thinking
from py_ontology.web.signin import Input

router = APIRouter()
Role = Literal["reasoning", "non_reasoning", "reviewer", "embedding", "rerank"]
ROLES = get_args(Role)
_publish = Lock()


class Change(Input):
    role: Role
    revision: int = Field(ge=0)
    endpoint: str = Field(default="", max_length=2048)
    model: str = Field(default="", max_length=512)
    api_key: str | None = Field(default=None, max_length=16384, repr=False)
    thinking: Thinking | None = None
    enabled: bool = True


class Masked(BaseModel):
    endpoint: str
    model: str
    has_key: bool
    managed: bool
    enabled: bool
    thinking: Thinking | None = None


class Configuration(BaseModel):
    revision: int
    roles: dict[str, Masked]


class Probe(BaseModel):
    success: bool = True
    dimensions: int | None = None


def managed(settings: Settings, role: str) -> bool:
    return role in settings.managed or (
        role == "rerank" and "rerank_enabled" in settings.managed
    )


@router.get("/configurations/models")
def inspect_models(request: Request) -> Configuration:
    settings = request.app.state.settings
    revision, stored = _secrets.read("models")
    roles = {}
    for role in ROLES:
        value = effective(settings, stored, role)
        enabled = bool(value)
        if role == "non_reasoning":
            enabled = role in settings.managed or role in stored
        if role == "reviewer" and not enabled:
            # Show the generator, but never suggest an override can reuse its key.
            value = effective(settings, stored, "reasoning")
        if role == "rerank" and managed(settings, role):
            enabled = settings.rerank_enabled
        url = value.endpoint if value else ""
        roles[role] = Masked(
            endpoint=url.split("?")[0].split("#")[0],
            model=value.model if value else "",
            has_key=bool(value and value.api_key and (role != "reviewer" or enabled)),
            managed=managed(settings, role),
            enabled=enabled,
            thinking=value.thinking if value else None,
        )
    return Configuration(revision=revision, roles=roles)


def _chat(endpoint: ModelEndpoint, *, tools: bool) -> None:
    if endpoint.deepseek:
        from py_ontology._deepseek import probe

        return probe(endpoint, tools=tools)
    url = endpoint.endpoint.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    headers = (
        {"Authorization": "Bearer " + endpoint.api_key} if endpoint.api_key else {}
    )
    with httpx.Client(timeout=20, trust_env=False, headers=headers) as client:

        def message(prompt: str, **options):
            res = client.post(
                url,
                json={
                    "model": endpoint.model,
                    "messages": [{"role": "user", "content": prompt}],
                    **options,
                },
            )
            res.raise_for_status()
            return res.json()["choices"][0]["message"]

        structured = message(
            "Return JSON with ok set to true.",
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "check", "strict": True, "schema": schema},
            },
        )
        if json.loads(structured["content"]).get("ok") is not True:
            raise ValueError()
        if not tools:
            return
        tool = message(
            "Call check with ok=true.",
            tools=[
                {
                    "type": "function",
                    "function": {"name": "check", "parameters": schema},
                }
            ],
            tool_choice="required",
        )
        call = tool["tool_calls"][0]["function"]
        if (
            call["name"] != "check"
            or json.loads(call["arguments"]).get("ok") is not True
        ):
            raise ValueError()


def _probe(role: str, value: ModelEndpoint) -> Probe:
    if role == "embedding":
        from auto_ontology.utils.embedding import _base_url, _text_prefix

        # A probe has its own client and never replaces or borrows the active index's credentials.
        headers = {"Authorization": "Bearer " + value.api_key} if value.api_key else {}
        dimensions = None
        with httpx.Client(timeout=20, trust_env=False, headers=headers) as client:
            for kind in ("query", "passage"):
                res = client.post(
                    _base_url(value.endpoint) + "/embeddings",
                    json={
                        "model": value.model,
                        "input": [_text_prefix(value.model, kind) + "test"],
                        "input_type": kind,
                        "modality": "text",
                        "truncate": "END",
                        "encoding_format": "float",
                    },
                )
                res.raise_for_status()
                (item,) = res.json()["data"]
                if item["index"] != 0:
                    raise ValueError()
                dimensions = len(normalize(item["embedding"], dimensions))
        return Probe(dimensions=dimensions)
    elif role == "rerank":
        from auto_ontology.utils.rerank import _ranking_url, _scores

        scores = _scores(
            "example",
            ["example"],
            url=_ranking_url(value.endpoint),
            model_name=value.model,
            api_key=value.api_key or "",
        )
        if not math.isfinite(scores[0]):
            raise ValueError()
    else:
        _chat(value, tools=role != "reviewer")
    return Probe()


def _validate(body: Change, request: Request) -> tuple[dict, Probe]:
    settings = request.app.state.settings
    revision, stored = _secrets.read("models")
    if body.revision != revision:
        raise _secrets.SettingsChanged("Settings changed. Reload before saving.")
    if managed(settings, body.role):
        raise HTTPException(409, "This role is managed at startup")
    if not body.enabled:
        if body.role not in {"non_reasoning", "reviewer", "rerank"}:
            raise HTTPException(422, "This model is required")
        stored.pop(body.role, None)
        return stored, Probe()
    try:
        url = body.endpoint.strip()
        parts = urlsplit(url)
        if parts.query or parts.fragment or "\\" in url:
            raise ValueError()
        previous = stored.get(body.role, {})
        key = body.api_key
        thinking = body.thinking
        if previous.get("endpoint") == url:
            if key is None:
                key = previous.get("api_key")
            if "thinking" not in body.model_fields_set:
                thinking = previous.get("thinking")
        if thinking is not None and body.role not in (
            "reasoning",
            "non_reasoning",
            "reviewer",
        ):
            raise ValueError()
        value = ModelEndpoint(url, body.model.strip(), key or None, thinking)
    except ValueError:
        raise HTTPException(
            422,
            "Provide a model and an HTTP(S) URL without credentials or query parameters. Only DeepSeek chat models accept thinking mode.",
        ) from None
    try:
        result = _probe(body.role, value)
    except Exception:
        raise HTTPException(
            422,
            "Model probe failed. Check the endpoint, credentials and required capabilities.",
        ) from None
    stored[body.role] = asdict(value)
    return stored, result


@router.post("/configurations/models/test")
def test_model(body: Change, request: Request) -> Probe:
    return _validate(body, request)[1]


@router.put("/configurations/models")
def save_model(body: Change, request: Request) -> Configuration:
    candidate, _ = _validate(body, request)
    from py_ontology._jobs import changing

    with _publish, changing(request, reviewer_only=body.role == "reviewer"):
        _secrets.save("models", candidate, body.revision)
        if body.role == "embedding":
            runtime.replace_endpoint(ModelEndpoint(**candidate["embedding"]))
        return inspect_models(request)
