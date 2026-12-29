# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Resolve one instance's settings without loading .env or mutating the caller."""

from __future__ import annotations

import ipaddress
import os
import re
import sys
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypedDict, Unpack
from urllib.parse import urlsplit

Thinking = Literal["enabled", "disabled"]


@dataclass(frozen=True, slots=True)
class ModelEndpoint:
    endpoint: str = field(repr=False)
    model: str
    api_key: str | None = field(default=None, repr=False)
    thinking: Thinking | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("A model name is required")
        if self.api_key is not None and not isinstance(self.api_key, str):
            raise ValueError("API key must be a string")
        if not isinstance(self.endpoint, str):
            raise ValueError("An endpoint URL is required")
        try:
            url = urlsplit(self.endpoint)
            valid = (
                url.scheme in {"http", "https"}
                and url.hostname
                and url.username is None
            )
            _ = url.port
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Use an HTTP(S) endpoint without embedded credentials")
        if self.deepseek and (
            url.scheme != "https"
            or url.query
            or url.fragment
            or url.port not in (None, 443)
        ):
            raise ValueError("Use the official DeepSeek HTTPS API base URL")
        if self.thinking is not None and (
            not self.deepseek or self.thinking not in ("enabled", "disabled")
        ):
            raise ValueError("DeepSeek thinking must be enabled or disabled")

    @property
    def deepseek(self) -> bool:
        return urlsplit(self.endpoint).hostname == "api.deepseek.com"


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path
    host: str
    port: int
    log_level: str
    admin_email: str | None = field(repr=False)
    admin_password: str | None = field(repr=False)
    reasoning: ModelEndpoint | None
    non_reasoning: ModelEndpoint | None
    embedding: ModelEndpoint | None
    rerank: ModelEndpoint | None
    rerank_enabled: bool
    sources: tuple[str, ...] = field(repr=False)
    managed: tuple[str, ...] = ()
    documentation_examples: bool = False
    reviewer: ModelEndpoint | None = None


def _env_model(env: Mapping[str, str], role: str) -> dict[str, str]:
    keys = ["endpoint", "model", "api_key"]
    if role in ("REASONING", "NON_REASONING", "REVIEWER"):
        keys.append("thinking")
    return {key: env[name] for key in keys if env.get(name := f"{role}_{key.upper()}")}


def _cli_model(
    prefix: str,
    current: Any,
    flags: Mapping[str, str],
    role_env: dict[str, str],
) -> dict[str, str]:
    """Override one startup role without looking up saved browser credentials."""
    if not isinstance(current, dict):
        raise ValueError(f"Invalid {prefix} configuration")
    previous = current.get("endpoint")
    endpoint = flags.get("endpoint", previous)
    if not endpoint:
        raise ValueError(
            f"Supply --{prefix}-endpoint or configure it in the environment or TOML"
        )
    if endpoint != previous:
        if "model" not in flags:
            raise ValueError(f"A new --{prefix}-endpoint requires --{prefix}-model")
        # A role key supplied alone in the environment can accompany a CLI pair.
        # Never transfer a key or provider settings from an existing URL.
        current = role_env if previous is None else {}
    if not flags.get("model", current.get("model")):
        raise ValueError(f"Supply --{prefix}-model")
    return {**current, **flags}


def _model(role: str, raw: Any) -> ModelEndpoint | None:
    if raw is None:
        return raw
    if isinstance(raw, dict):
        try:
            raw = ModelEndpoint(**raw)
        except (TypeError, ValueError):
            pass
    if isinstance(raw, ModelEndpoint):
        if raw.thinking is not None and role not in (
            "reasoning",
            "non_reasoning",
            "reviewer",
        ):
            raise ValueError("Only chat models accept a thinking setting")
        return raw
    raise ValueError(
        f"Invalid {role} settings. Check endpoint, model, optional api_key and DeepSeek thinking mode"
    )


def _boolean(value: Any, name: str = "rerank_enabled") -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise ValueError(f"{name} must be true or false")


class ServiceOptions(TypedDict, total=False):
    config: str | Path
    data_dir: str | Path
    host: str
    port: int
    log_level: str
    admin_email: str
    admin_password: str
    reasoning: ModelEndpoint
    non_reasoning: ModelEndpoint
    reviewer: ModelEndpoint
    embedding: ModelEndpoint
    rerank: ModelEndpoint
    rerank_enabled: bool
    sources: Sequence[str]
    documentation_examples: bool


def load_settings(
    *,
    environ: Mapping[str, str] | None = None,
    _cli_models: Mapping[str, Mapping[str, str]] | None = None,
    **overrides: Unpack[ServiceOptions],
) -> Settings:
    if overrides.keys() - ServiceOptions.__annotations__.keys():
        raise TypeError("Unknown service option")
    config = overrides.pop("config", None)
    env = os.environ if environ is None else environ
    values: dict[str, Any] = {}
    if config is not None:
        path = Path(config).expanduser().absolute()
        with path.open("rb") as fp:
            try:
                values = tomllib.load(fp)
            except tomllib.TOMLDecodeError:
                raise ValueError("Invalid TOML configuration") from None
        if values.keys() - Settings.__dataclass_fields__.keys():
            raise ValueError("Unknown option in TOML configuration")
        if "data_dir" in values:
            if not isinstance(values["data_dir"], str):
                raise ValueError("data_dir must be a path")
            values["data_dir"] = path.parent / Path(values["data_dir"]).expanduser()

    for key, name in {
        "data_dir": "PY_ONTOLOGY_DATA_DIR",
        "port": "PY_ONTOLOGY_PORT",
        "host": "PY_ONTOLOGY_HOST",
        "log_level": "PY_ONTOLOGY_LOG_LEVEL",
        "admin_email": "AUTO_ONTOLOGY_ADMIN_EMAIL",
        "admin_password": "AUTO_ONTOLOGY_ADMIN_PASSWORD",
        "rerank_enabled": "RERANK_ENABLED",
        "documentation_examples": "PY_ONTOLOGY_DOCUMENTATION_EXAMPLES",
    }.items():
        if env.get(name):
            values[key] = env[name]

    if "CONNECTION_STRINGS" in env:
        values["sources"] = [
            url.strip()
            for url in re.split(r"[,\r\n]", env["CONNECTION_STRINGS"])
            if url.strip()
        ]
    # An override selects an entire endpoint. Never send a lower-priority
    # API key to an unrelated server. Embeddings require an explicit model.
    shared = _env_model(env, "DEFAULT_MODELS")
    for key, prefix in (
        ("reasoning", "REASONING"),
        ("non_reasoning", "NON_REASONING"),
        ("reviewer", "REVIEWER"),
        ("embedding", "EMBED"),
        ("rerank", "RERANK"),
    ):
        spec = _env_model(env, prefix)
        flags = (_cli_models or {}).get(key)
        # A CLI embedding model can use the shared endpoint if this role
        # doesn't already have its own settings in the environment or TOML.
        if spec or (shared and (key == "reasoning" or (flags and key not in values))):
            defaults = shared.copy()
            if key in ("embedding", "rerank"):
                defaults.pop("model", None)
            if (
                not shared.get("endpoint")
                or spec.get("endpoint", shared["endpoint"]) != shared["endpoint"]
            ):
                defaults.pop("api_key", None)
            values[key] = defaults | spec
        if flags:
            values[key] = _cli_model(prefix.lower(), values.get(key, {}), flags, spec)

    values.update({name: val for name, val in overrides.items() if val is not None})

    if sys.platform == "win32":
        root = Path(env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        root = Path(env.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    directory = values.get("data_dir", root / "py-ontology")
    if not isinstance(directory, (str, Path)) or not directory:
        raise ValueError("data_dir cannot be empty")
    address = values.get("host", "127.0.0.1")
    if address == "localhost":
        address = "127.0.0.1"
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        raise ValueError("host must be a loopback address") from None
    if not isinstance(address, str) or not ip.is_loopback:
        raise ValueError("host must be a loopback address")
    number = values.get("port", 3010)
    if isinstance(number, str) and number.isascii() and number.isdecimal():
        number = int(number)
    if type(number) is not int or not 0 <= number <= 65535:
        raise ValueError("port must be between 0 and 65535")
    level = str(values.get("log_level", "INFO")).upper()
    if level not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}:
        raise ValueError("Invalid log level")
    urls = values.get("sources", ())
    if not isinstance(urls, (tuple, list)) or not all(
        isinstance(url, str) and "://" in url for url in urls
    ):
        raise ValueError("sources must be a list of connection URLs")
    for name in ("admin_email", "admin_password"):
        if name in values and not isinstance(values[name], str):
            raise ValueError(f"{name} must be a string")
    main = _model("reasoning", values.get("reasoning"))
    rank = _model("rerank", values.get("rerank"))
    enabled = _boolean(values.get("rerank_enabled", False))
    if enabled and not rank:
        raise ValueError("Reranking requires a configured rerank endpoint")
    return Settings(
        managed=tuple(
            sorted(
                values.keys()
                & {
                    "sources",
                    "reasoning",
                    "non_reasoning",
                    "reviewer",
                    "embedding",
                    "rerank",
                    "rerank_enabled",
                }
            )
        ),
        data_dir=Path(directory).expanduser().absolute(),
        host=str(ip),
        port=number,
        log_level=level,
        admin_email=values.get("admin_email"),
        admin_password=values.get("admin_password"),
        reasoning=main,
        non_reasoning=_model("non_reasoning", values.get("non_reasoning")) or main,
        reviewer=_model("reviewer", values.get("reviewer")),
        embedding=_model("embedding", values.get("embedding")),
        rerank=rank,
        rerank_enabled=enabled,
        sources=tuple(urls),
        documentation_examples=_boolean(
            values.get("documentation_examples", False), "documentation_examples"
        ),
    )
