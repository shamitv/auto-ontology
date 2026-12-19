# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""DeepSeek Chat Completions for the local service.

Only the outbound HTTP payload contains the provider's tool continuation.
LangChain callbacks, persisted trajectories and public replies get ordinary
AI messages. Avoid handing raw responses to a logging SDK.
"""

from collections.abc import Sequence
import json
from typing import Any, Literal

import httpx
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    ToolMessage,
    convert_to_openai_messages,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, Field, PrivateAttr, SecretStr

from py_ontology.config import ModelEndpoint, Thinking


class _ToolReply(AIMessage):
    # PrivateAttr is invisible to repr, model_dump and LangChain serialization.
    # Drop it from pickle too. The original message only lives for this turn.
    _continuation: SecretStr | None = PrivateAttr(default=None)

    def __getstate__(self) -> dict[str, Any]:
        state = super().__getstate__()
        state["__pydantic_private__"] = {"_continuation": None}
        return state


class DeepSeekChat(BaseChatModel):
    model_name: str
    thinking: Thinking
    url: str
    api_key: SecretStr = Field(exclude=True, repr=False)
    max_tokens: int
    temperature: float
    timeout: float

    @property
    def _llm_type(self) -> str:
        return "deepseek"

    def bind_tools(
        self, tools: Sequence[Any], **kwargs: Any
    ) -> Runnable[LanguageModelInput, AIMessage]:
        return self.bind(tools=[convert_to_openai_tool(t) for t in tools], **kwargs)

    def with_structured_output(
        self, schema: type[BaseModel], **kwargs: Any
    ) -> Runnable[LanguageModelInput, BaseModel]:
        # DeepSeek supports JSON mode, but not OpenAI's json_schema response
        # format. Keep validation failures visible to the normal retry loop.
        instruction = (
            "Return only a JSON object satisfying this JSON schema. "
            "Return the instance, not the schema.\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        structured = self.bind(json_instruction=instruction, **kwargs)
        return structured | RunnableLambda(
            lambda m: schema.model_validate_json(m.content)
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        *,
        tools: list[dict] | None = None,
        json_instruction: str | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        wire = convert_to_openai_messages(messages)
        payload = {
            "model": self.model_name,
            "messages": wire,
            "thinking": {"type": self.thinking},
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if stop:
            payload["stop"] = stop
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
            if self.thinking == "enabled":
                for original, outgoing in zip(messages, wire, strict=True):
                    if (
                        isinstance(original, _ToolReply)
                        and original._continuation is not None
                    ):
                        outgoing["reasoning_content"] = (
                            original._continuation.get_secret_value()
                        )
        if json_instruction:
            wire.insert(0, {"role": "system", "content": json_instruction})
            payload["response_format"] = {"type": "json_object"}

        # Never include the response body (including provider error details)
        # or the request headers in errors returned to the worker or UI.
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as http:
                response = http.post(
                    self.url,
                    json=payload,
                    headers={
                        "Authorization": "Bearer " + self.api_key.get_secret_value()
                    },
                )
        except httpx.TimeoutException:
            raise RuntimeError("DeepSeek chat request timed out") from None
        except (httpx.RequestError, UnicodeError):
            raise RuntimeError("Connection error calling DeepSeek chat") from None
        if not response.is_success:
            raise RuntimeError(
                f"DeepSeek chat request failed (HTTP {response.status_code})"
            )
        try:
            data = response.json()
            choice = data["choices"][0]
            message = choice["message"]
            if choice["finish_reason"] not in ("stop", "tool_calls"):
                raise ValueError()
            if self.thinking == "disabled" and message.get("reasoning_content"):
                raise ValueError()
            calls = [
                {
                    "id": item["id"],
                    "name": item["function"]["name"],
                    "args": json.loads(item["function"]["arguments"]),
                }
                for item in message.get("tool_calls") or []
            ]
            usage = data.get("usage")
            reply = _ToolReply(
                content=message.get("content") or "",
                tool_calls=calls,
                response_metadata={
                    "model_name": data["model"],
                    "thinking": self.thinking,
                    "finish_reason": choice["finish_reason"],
                },
                usage_metadata={
                    "input_tokens": usage["prompt_tokens"],
                    "output_tokens": usage["completion_tokens"],
                    "total_tokens": usage["total_tokens"],
                    "input_token_details": {
                        "cache_read": usage.get("prompt_cache_hit_tokens", 0)
                    },
                }
                if usage
                else None,
            )
            if tools and self.thinking == "enabled":
                reply._continuation = SecretStr(message["reasoning_content"])
        except (KeyError, TypeError, IndexError, ValueError):
            raise ValueError("Invalid or incomplete DeepSeek response") from None
        return ChatResult(generations=[ChatGeneration(message=reply)])


def client(
    endpoint: ModelEndpoint,
    *,
    model: str | None = None,
    temperature: float = 0,
    max_tokens: int = 8192,
    timeout: float = 20,
) -> DeepSeekChat:
    if not endpoint.deepseek or not endpoint.api_key:
        raise ValueError("DeepSeek requires the official endpoint and an API key")
    base = endpoint.endpoint.rstrip("/").removesuffix("/chat/completions")
    return DeepSeekChat(
        url=base + "/chat/completions",
        api_key=SecretStr(endpoint.api_key),
        model_name=model or endpoint.model,
        thinking=endpoint.thinking or "enabled",
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
        cache=False,
    )


class _Check(BaseModel, extra="forbid"):
    ok: Literal[True]


def probe(endpoint: ModelEndpoint, *, tools: bool = True) -> None:
    """Exercise JSON validation and, for agents, a full tool round trip."""
    chat = client(endpoint, max_tokens=1024)
    chat.with_structured_output(_Check).invoke('Return JSON {"ok": true}.')
    if not tools:
        return
    bound = chat.bind_tools(
        [
            {
                "type": "function",
                "function": {"name": "check", "parameters": _Check.model_json_schema()},
            }
        ]
    )
    prompt = HumanMessage(
        content="Call check exactly once with ok=true. Reply with only the text returned by the tool."
    )
    reply = bound.invoke([prompt])
    (call,) = reply.tool_calls
    if call["name"] != "check" or call["args"].get("ok") is not True:
        raise ValueError("DeepSeek tool check failed")
    result = ToolMessage(content="verified", tool_call_id=call["id"])
    final = bound.invoke([prompt, reply, result])
    if final.tool_calls or final.content.strip() != result.content:
        raise ValueError("DeepSeek tool continuation failed")
