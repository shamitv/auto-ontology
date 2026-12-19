# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the local DeepSeek adapter without contacting a provider."""

import json
from pathlib import Path
import pickle

import httpx
from langchain_core.messages import HumanMessage, ToolMessage
from pydantic import BaseModel
import pytest

from auto_ontology.dal import session
from auto_ontology.utils import llm_invoke
from py_ontology import _deepseek, _runtime
from py_ontology.web.models import _probe

from py_ontology.config import ModelEndpoint, load_settings

URL = "https://api.deepseek.com"
MODEL = "deepseek-flash"


def test_explicit_modes_and_inherited_endpoint(tmp_path: Path) -> None:
    file = tmp_path / "settings.toml"
    file.write_text(f"""
    [reasoning]
    endpoint = "{URL}"
    model = "{MODEL}"
    thinking = "disabled"
    """)
    settings = load_settings(config=file, environ={})
    assert (
        settings.reasoning
        == settings.non_reasoning
        == ModelEndpoint(URL, MODEL, thinking="disabled")
    )
    settings = load_settings(
        environ={
            "DEFAULT_MODELS_ENDPOINT": URL,
            "DEFAULT_MODELS_MODEL": MODEL,
            "DEFAULT_MODELS_API_KEY": "secret",
            "REASONING_THINKING": "enabled",
            "NON_REASONING_THINKING": "disabled",
            "EMBED_ENDPOINT": "http://localhost:8070",
            "EMBED_MODEL": "local",
        }
    )
    assert settings.reasoning == ModelEndpoint(URL, MODEL, "secret", "enabled")
    assert settings.non_reasoning == ModelEndpoint(URL, MODEL, "secret", "disabled")
    assert settings.embedding == ModelEndpoint("http://localhost:8070", "local")
    assert settings.reviewer is None
    assert "secret" not in repr(settings)


def test_reviewer_startup_precedence_and_endpoint_isolation(tmp_path: Path) -> None:
    file = tmp_path / "settings.toml"
    file.write_text(f"""
    [reviewer]
    endpoint = "{URL}"
    model = "{MODEL}"
    thinking = "disabled"
    api_key = "private"
    """)
    settings = load_settings(config=file, environ={})
    assert settings.reviewer == ModelEndpoint(URL, MODEL, "private", "disabled")
    assert "reviewer" in settings.managed and "private" not in repr(settings)
    env = dict(
        DEFAULT_MODELS_ENDPOINT="http://localhost:8000",
        DEFAULT_MODELS_MODEL="generator",
        DEFAULT_MODELS_API_KEY="generator-key",
        REVIEWER_ENDPOINT=URL,
        REVIEWER_MODEL="alternative",
        REVIEWER_THINKING="enabled",
    )
    assert load_settings(config=file, environ=env).reviewer == ModelEndpoint(
        URL, "alternative", thinking="enabled"
    )
    env["REVIEWER_API_KEY"] = "another-key"
    assert load_settings(config=file, environ=env).reviewer.api_key == "another-key"
    local = ModelEndpoint("http://localhost:9000", "local")
    assert load_settings(config=file, environ=env, reviewer=local).reviewer == local


def test_reviewer_follows_actual_generator_until_overridden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(session, "is_local", lambda: True)
    roles = _runtime.Models(reasoning=ModelEndpoint(URL, MODEL, "private", "enabled"))
    monkeypatch.setattr(_runtime, "current", lambda: roles)
    generator = llm_invoke.get_llm_client()
    assert llm_invoke.get_sql_reviewer_client(generator) is generator
    roles = _runtime.Models(reviewer=ModelEndpoint(URL, MODEL, "separate", "disabled"))

    def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer separate"
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"}
        assert "tools" not in body
        return _reply("review", thinking=False)

    monkeypatch.setattr(httpx.Client, "send", send)
    reviewer = llm_invoke.get_sql_reviewer_client(generator)
    assert reviewer.invoke("test").content == "review"
    roles = _runtime.Models(reviewer=ModelEndpoint(URL, MODEL))
    with pytest.raises(ValueError, match="API key"):
        llm_invoke.get_sql_reviewer_client(generator)


def test_thinking_requires_official_https_chat_endpoint() -> None:
    for url in ("http://api.deepseek.com", URL + ".example.org", URL + "?key=secret"):
        with pytest.raises(ValueError):
            ModelEndpoint(url, MODEL, thinking="disabled")
    assert not ModelEndpoint("https://example.org", MODEL).deepseek
    with pytest.raises(ValueError, match="Only chat models"):
        load_settings(
            environ={}, embedding=ModelEndpoint(URL, MODEL, thinking="enabled")
        )
    with pytest.raises(ValueError, match="thinking"):
        load_settings(
            environ={
                "REASONING_ENDPOINT": URL,
                "REASONING_MODEL": MODEL,
                "REASONING_THINKING": "false",
            }
        )


def _reply(content: str, *, thinking: bool, tool: bool = False) -> httpx.Response:
    assistant = {"content": content}
    if thinking:
        assistant["reasoning_content"] = "private-continuation"
    if tool:
        assistant["tool_calls"] = [
            {
                "id": "test_id",
                "type": "function",
                "function": {"name": "check", "arguments": '{"ok":true}'},
            }
        ]
    return httpx.Response(
        200,
        json={
            "model": MODEL,
            "choices": [
                {
                    "message": assistant,
                    "finish_reason": "tool_calls" if tool else "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 13,
                "completion_tokens": 7,
                "total_tokens": 20,
                "prompt_cache_hit_tokens": 5,
            },
        },
    )


@pytest.mark.parametrize("mode", ["enabled", "disabled"])
def test_probe_uses_json_mode_and_completes_tool_exchange(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    calls = []
    thinking = mode == "enabled"

    def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        assert str(request.url) == URL + "/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-credential"
        body = json.loads(request.content)
        calls.append(body)
        assert body["thinking"] == {"type": mode}
        assert body["model"] == MODEL
        if len(calls) == 1:
            assert body["response_format"] == {"type": "json_object"}
            assert "JSON" in body["messages"][0]["content"]
            return _reply('{"ok":true}', thinking=thinking)
        assert body["tool_choice"] == "auto"
        assert body["tools"][0]["function"]["name"] == "check"
        if len(calls) == 2:
            return _reply("", thinking=thinking, tool=True)
        previous, result = body["messages"][-2:]
        assert result["tool_call_id"] == previous["tool_calls"][0]["id"] == "test_id"
        if thinking:
            assert previous["reasoning_content"] == "private-continuation"
        else:
            assert "reasoning_content" not in previous
        return _reply(result["content"], thinking=thinking)

    monkeypatch.setattr(httpx.Client, "send", send)
    endpoint = ModelEndpoint(URL + "/chat/completions", MODEL, "test-credential", mode)
    assert _probe("reasoning", endpoint).success
    assert len(calls) == 3
    calls.clear()
    assert _probe("reviewer", endpoint).success
    assert len(calls) == 1 and "tools" not in calls[0]


def test_worker_roles_use_local_schema_validation_and_private_continuation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    roles = _runtime.Models(
        reasoning=ModelEndpoint(URL, MODEL, "test-credential", "enabled"),
        non_reasoning=ModelEndpoint(URL, MODEL, "test-credential", "disabled"),
    )
    monkeypatch.setattr(session, "is_local", lambda: True)
    monkeypatch.setattr(_runtime, "current", lambda: roles)
    calls = []

    def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) <= 2:
            assert body["thinking"] == {"type": "disabled"}
            assert "count" in body["messages"][0]["content"]
            return _reply("{}" if len(calls) == 1 else '{"count":4}', thinking=False)
        assert body["thinking"] == {"type": "enabled"}
        if len(calls) == 3:
            return _reply("", thinking=True, tool=True)
        assert body["messages"][-2]["reasoning_content"] == "private-continuation"
        return _reply("verified", thinking=True)

    monkeypatch.setattr(httpx.Client, "send", send)

    class Count(BaseModel):
        count: int

    prompt = HumanMessage(content="Test")
    validated = llm_invoke.safe_invoke_with_structured_output(
        llm_invoke.get_non_reasoning_llm_client(), [prompt], Count
    )
    assert validated == Count(count=4)
    chat = llm_invoke.get_llm_client()
    assert "test-credential" not in repr(chat) + chat.model_dump_json()
    tools = chat.bind_tools([{"type": "function", "function": {"name": "check"}}])
    reply = tools.invoke([prompt])
    assert reply.usage_metadata["total_tokens"] == 20
    assert reply.usage_metadata["input_token_details"]["cache_read"] == 5
    assert "private-continuation" not in repr(reply) + reply.model_dump_json()
    assert b"private-continuation" not in pickle.dumps(reply)
    result = ToolMessage(content="verified", tool_call_id="test_id")
    assert tools.invoke([prompt, reply, result]).content == "verified"
    assert len(calls) == 4
    assert "private-continuation" not in caplog.text
    assert "test-credential" not in caplog.text


def test_provider_errors_are_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="API key"):
        _deepseek.client(ModelEndpoint(URL, MODEL))
    chat = _deepseek.client(ModelEndpoint(URL, MODEL, "test-credential"))

    def fail(self, request: httpx.Request, **kwargs) -> httpx.Response:
        return httpx.Response(401, text="invalid key test-credential")

    monkeypatch.setattr(httpx.Client, "send", fail)
    with pytest.raises(RuntimeError, match="HTTP 401") as err:
        chat.invoke("Test")
    assert "test-credential" not in str(err.value)
