# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Bind the owner's explicit embedding settings to a single local instance."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import Lock
from typing import TYPE_CHECKING

from auto_ontology.dal import session

if TYPE_CHECKING:
    from auto_ontology.utils.embedding import EmbedParams
    from auto_ontology.vdb.base import VectorStore
    from auto_ontology.vdb.profile import Profile
    from py_ontology.config import ModelEndpoint


_params: EmbedParams | None = None
_profile: Profile | None = None
_lock = Lock()


def replace_endpoint(endpoint: ModelEndpoint | None) -> None:
    """Discard cached parameters and identity after saving a new endpoint."""
    global _params, _profile
    from auto_ontology.utils.embedding import EmbedParams, release_client

    params = (
        EmbedParams(endpoint.model, endpoint.endpoint, endpoint.api_key or "")
        if endpoint
        else None
    )
    with _lock:
        previous, _params = _params, params
        _profile = None
        if previous and previous != params:
            release_client(previous)


@contextmanager
def configure(endpoint: ModelEndpoint | None) -> Iterator[None]:
    """Share configuration with worker threads. Leave startup network-free."""
    if endpoint:
        replace_endpoint(endpoint)
    try:
        yield
    finally:
        if _params is not None:
            replace_endpoint(None)


def configured() -> bool:
    return session.is_local() and _params is not None


def parameters() -> EmbedParams:
    if not session.is_local() or _params is None:
        raise RuntimeError("Configure an embedding endpoint and model first")
    return _params


def current_profile() -> Profile:
    global _profile
    from auto_ontology.vdb.profile import probe

    with _lock:
        params = parameters()
        if _profile is None:
            _profile = probe(params)
        return _profile


def local_writer(factory: Callable[[], VectorStore]) -> VectorStore | None:
    """Capture reset versions and probe before a transactional replacement.

    Legacy writers open their separate connection lazily after embedding.
    """
    if not session.is_local():
        return None
    writer = factory()
    current_profile()
    return writer
