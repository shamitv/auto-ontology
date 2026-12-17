# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Embedding identity and the on-disk representation of local vectors."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import numpy as np

if TYPE_CHECKING:
    from auto_ontology.utils.embedding import EmbedParams


class ReindexRequired(RuntimeError):
    """The requested collection cannot safely answer with this model."""


@dataclass(frozen=True)
class Profile:
    identity: str
    dimensions: int

    @classmethod
    def from_params(cls, params: EmbedParams, dimensions: int) -> Profile:
        from auto_ontology.utils.embedding import _base_url, _text_prefix

        url = urlsplit(params.embed_invoke_url)
        if (
            url.username is not None
            or not url.hostname
            or url.scheme not in {"http", "https"}
        ):
            raise ValueError("Invalid embedding endpoint")
        if dimensions < 1 or not params.model_name.strip():
            raise ValueError("Expected a model with positive dimensions")
        endpoint = _base_url(url._replace(query="", fragment="").geturl())
        identity = json.dumps(
            {
                "endpoint": endpoint,
                "model": params.model_name,
                "query_prefix": _text_prefix(params.model_name, "query"),
                "passage_prefix": _text_prefix(params.model_name, "passage"),
                "modality": params.embed_modality,
            },
            sort_keys=True,
        )
        return cls(identity, dimensions)


def normalize(values: Any, dimensions: int | None = None) -> np.ndarray:
    """Normalize in double precision before conversion to little-endian float32."""
    raw = np.asarray(values)
    if raw.ndim != 1 or raw.size == 0 or raw.dtype.kind not in "fiu":
        raise ValueError("Expected a nonempty numeric vector")
    if dimensions is not None and raw.size != dimensions:
        raise ValueError(
            f"Expected {dimensions} embedding dimensions, received {raw.size}"
        )
    vector = raw.astype(np.float64)
    if not np.isfinite(vector).all():
        raise ValueError("Nonfinite embedding")
    scale = np.abs(vector).max()
    if not scale:
        raise ValueError("Zero-norm embedding")
    vector /= scale
    return (vector / np.linalg.norm(vector)).astype("<f4")


def decode(blob: bytes, dimensions: int) -> np.ndarray:
    if len(blob) != dimensions * 4:
        raise ValueError("Invalid stored vector length")
    return np.frombuffer(blob, dtype="<f4")


def probe(params: EmbedParams) -> Profile:
    """Verify both input roles. A failed or partial probe publishes nothing."""
    from auto_ontology.utils.embedding import embed_texts

    (query,) = embed_texts(
        ["Py-Ontology query probe"], params, "query", timeout=30, retries=0
    )
    dimensions = len(normalize(query))
    (passage,) = embed_texts(
        ["Py-Ontology document probe"], params, "passage", timeout=30, retries=0
    )
    normalize(passage, dimensions)
    return Profile.from_params(params, dimensions)
