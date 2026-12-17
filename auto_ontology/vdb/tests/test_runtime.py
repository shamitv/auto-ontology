# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise configured local writers and retrievers without an external server."""

import json
from pathlib import Path

import httpx
import pytest

from auto_ontology.dal import session
from auto_ontology.semantic.embed import build_semantic_embedder
from auto_ontology.utils import embedding
from auto_ontology.utils.retriever import get_data_objects_retriever
from auto_ontology.vdb import DATA_VDB_COLLECTION, get_data_vdb, shared_vdb
from auto_ontology.vdb.tests.test_vector_contract import record
from py_ontology import ModelEndpoint
from py_ontology._storage import open_storage


def test_keyless_instance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    def answer(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        payload = json.loads(request.content)
        assert payload["model"] == "local"
        requests.append(payload["input_type"])
        return httpx.Response(
            200, json={"data": [{"index": 0, "embedding": [1.0, 0.0]}]}
        )

    client = httpx.Client(transport=httpx.MockTransport(answer))
    build = embedding._new_client
    monkeypatch.setattr(embedding, "_new_client", lambda params: build(params, client))
    monkeypatch.setenv("EMBED_API_KEY", "unrelated-credential")
    with open_storage(tmp_path, ModelEndpoint("http://example.org/v1", "local")):
        assert not requests
        assert build_semantic_embedder("shop") is not None
        db = shared_vdb(DATA_VDB_COLLECTION)
        assert get_data_vdb().run([record("a", [1, 0])]) == 1
        assert requests == ["query", "passage"]
        hits = get_data_objects_retriever().query(
            "test", vdb_kwargs={"where": {"database_name": "shop"}}
        )
        assert hits[0]["metadata"]["id"] == "a"
        with (
            session.write_transaction(),
            pytest.raises(RuntimeError, match="transaction"),
        ):
            embedding.embed_texts(["test"], embedding.get_embed_params(), "query")
    assert client.is_closed
    with open_storage(tmp_path):
        assert db is not shared_vdb(DATA_VDB_COLLECTION)
        assert build_semantic_embedder("shop") is None
        with pytest.raises(RuntimeError, match="Configure"):
            get_data_objects_retriever()
