# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Resolve private settings once per worker revision, without modifying os.environ."""

from dataclasses import dataclass
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from py_ontology._sources import Source

from py_ontology.config import ModelEndpoint, Settings
from py_ontology import _secrets


def effective(
    settings: Settings, stored: dict[str, Any], role: str
) -> ModelEndpoint | None:
    if role in settings.managed:
        return getattr(settings, role)
    if role in stored:
        return ModelEndpoint(**stored[role])
    if role == "non_reasoning":
        return effective(settings, stored, "reasoning")
    return None


@dataclass(frozen=True)
class Models:
    revision: int = 0
    reasoning: ModelEndpoint | None = None
    non_reasoning: ModelEndpoint | None = None
    embedding: ModelEndpoint | None = None
    rerank: ModelEndpoint | None = None
    reviewer: ModelEndpoint | None = None

    @classmethod
    def resolve(cls, settings: Settings) -> "Models":
        revision, stored = _secrets.read("models")
        roles = {
            name: effective(settings, stored, name)
            for name in (
                "reasoning",
                "non_reasoning",
                "embedding",
                "rerank",
                "reviewer",
            )
        }
        if (
            "rerank_enabled" in settings.managed or "rerank" in settings.managed
        ) and not settings.rerank_enabled:
            roles["rerank"] = None
        return cls(revision, **roles)

    @property
    def missing(self) -> list[str]:
        return [k for k in ("reasoning", "embedding") if getattr(self, k) is None]


# The service and each spawned worker have private interpreters. Thread
# pools within one worker must all see the same settings.
_current = Models()
_sources: dict[str, "Source"] = {}
_ready: tuple[str, ...] = ()


def publish_ready(names: set[str]) -> None:
    """Let metadata requests scope retrieval without opening warehouse sockets."""
    global _ready
    _ready = tuple(sorted(names))


def ready_names() -> tuple[str, ...]:
    return _ready


def install(models: Models, sources: tuple["Source", ...] = ()) -> None:
    global _current, _sources
    publish_ready(set())
    _current = models
    _sources = {source.name: source for source in sources}


def source_for(name: str) -> "Source | None":
    return _sources.get(name)


def current() -> Models:
    return _current
