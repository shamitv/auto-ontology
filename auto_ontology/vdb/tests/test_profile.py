# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Model changes and invalid vectors must fail before any scoring or writes."""

from typing import Any

import numpy as np
import pytest

from auto_ontology.utils import embedding
from auto_ontology.vdb.profile import Profile, decode, normalize, probe


@pytest.mark.parametrize(
    "value", [None, [], [0, 0], [np.nan], [np.inf], ["42"], [True], [[3, 4]]]
)
def test_invalid(value: Any) -> None:
    with pytest.raises(ValueError):
        normalize(value)


def test_encoding() -> None:
    blob = normalize([3e280, 4e280]).tobytes()
    assert blob == np.array([0.6, 0.8], dtype="<f4").tobytes()
    assert decode(blob, 2).tolist() == pytest.approx([0.6, 0.8])
    with pytest.raises(ValueError):
        decode(blob, 3)
    with pytest.raises(ValueError):
        normalize([1, 2], 1)


def test_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    params = embedding.EmbedParams(
        "demo", "https://example.org/v1/embeddings?key=hidden", "private"
    )
    monkeypatch.setattr(embedding, "embed_texts", lambda *a, **kw: [[1, 2]])
    model = probe(params)
    assert model == Profile.from_params(
        embedding.EmbedParams("demo", "https://example.org/v1"), 2
    )
    assert "hidden" not in model.identity and "private" not in model.identity
    assert model != Profile.from_params(
        embedding.EmbedParams("other", "https://example.org/v1"), 2
    )
    assert model != Profile.from_params(params, 3)
    monkeypatch.setattr(
        embedding,
        "embed_texts",
        lambda text, p, role, **kw: [[1, 2] if role == "query" else [1]],
    )
    with pytest.raises(ValueError, match="dimensions"):
        probe(params)
