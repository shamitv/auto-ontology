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


@contextmanager
def configure(endpoint: ModelEndpoint | None) -> Iterator[None]:
    """Share configuration with worker threads. Leave startup network-free."""
    global _params, _profile
    if endpoint:
        from auto_ontology.utils.embedding import EmbedParams

        _params = EmbedParams(endpoint.model, endpoint.endpoint, endpoint.api_key or "")
    try:
        yield
    finally:
        if _params is not None:
            from auto_ontology.utils.embedding import release_client

            params, _params = _params, None
            _profile = None
            release_client(params)


def configured() -> bool:
    return session.is_local() and _params is not None


def parameters() -> EmbedParams:
    if not session.is_local() or _params is None:
        raise RuntimeError("Configure an embedding endpoint and model first")
    return _params


def current_profile() -> Profile:
    global _profile
    from auto_ontology.vdb.profile import probe

    params = parameters()
    with _lock:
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
