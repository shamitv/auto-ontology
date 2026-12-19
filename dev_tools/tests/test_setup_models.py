# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Real loopback HTTP probes against an ephemeral provider."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from fastapi.testclient import TestClient
import pytest

from dev_tools.tests.test_local_web import login, invite_viewer, OWNER, PASSWORD
from py_ontology._server import create_app
from py_ontology._storage import open_storage
from py_ontology.config import ModelEndpoint, load_settings
from py_ontology.web.accounts import bootstrap
from auto_ontology.vdb import runtime

PATH = "/api/configurations/models"


@pytest.fixture
def provider():
    calls = []

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers.get("authorization")))
            if body["model"] == "broken":
                self.send_error(400, "private-error")
                return
            if self.path == "/v1/chat/completions":
                message = (
                    {"content": '{"ok":true}'}
                    if "response_format" in body
                    else {
                        "tool_calls": [
                            {"function": {"name": "check", "arguments": '{"ok":true}'}}
                        ]
                    }
                )
                if "tools" not in body and "response_format" not in body:
                    message = {"role": "assistant", "content": "ok"}
                data = {
                    "choices": [
                        {"message": message, "index": 0, "finish_reason": "stop"}
                    ]
                }
            elif self.path == "/v1/embeddings":
                data = {"data": [{"index": 0, "embedding": [1, 2, 3]}]}
            elif self.path == "/v1/rerank":
                data = {"results": [{"index": 0, "relevance_score": 1}]}
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", calls
        finally:
            server.shutdown()
            thread.join()


def test_model_save(tmp_path: Path, provider):
    url, calls = provider
    with open_storage(tmp_path), TestClient(create_app()) as client:
        bootstrap(OWNER, PASSWORD)
        assert client.get(PATH).status_code == 401
        login(client)
        candidate = dict(
            role="reasoning",
            revision=0,
            model="chat",
            endpoint=url,
            api_key="my-private-key",
        )
        assert client.post(PATH + "/test", json=candidate).status_code == 200
        assert client.get(PATH).json()["revision"] == 0
        assert not (tmp_path / "settings.key").exists()
        result = client.put(PATH, json=candidate)
        assert result.status_code == 200, result.text
        assert result.json()["roles"]["reasoning"]["has_key"]
        assert "my-private-key" not in result.text
        assert client.put(PATH, json=candidate).status_code == 409
        assert calls == [("/v1/chat/completions", "Bearer my-private-key")] * 4
        candidate.pop("api_key")
        candidate.update(revision=1, model="broken", endpoint=url + "/other")
        failed = client.put(PATH, json=candidate)
        assert failed.status_code == 422
        assert "private-error" not in failed.text
        assert calls[-1][1] is None
        assert client.get(PATH).json()["roles"]["reasoning"]["model"] == "chat"
        candidate.update(role="embedding", model="small", endpoint=url)
        assert client.post(PATH + "/test", json=candidate).json()["dimensions"] == 3
        assert not runtime.configured()
        assert client.put(PATH, json=candidate).status_code == 200
        assert runtime.configured()
        candidate.update(role="rerank", revision=2, endpoint=url + "/rerank")
        assert client.put(PATH, json=candidate).status_code == 200
        assert calls[-1] == ("/v1/rerank", None)
        size = len(calls)
        assert (
            client.put(
                PATH, json={"role": "rerank", "revision": 3, "enabled": False}
            ).status_code
            == 200
        )
        assert len(calls) == size
        login(client, invite_viewer(client))
        assert client.get(PATH).status_code == 403
        assert client.post(PATH + "/test", json=candidate).status_code == 403
    with open_storage(tmp_path):
        assert runtime.parameters().model_name == "small"
        settings = load_settings(
            environ={"REASONING_MODEL": "external", "REASONING_ENDPOINT": url}
        )
        with TestClient(create_app(settings=settings)) as client:
            login(client)
            role = client.get(PATH).json()["roles"]["reasoning"]
            assert role["managed"] and not role["has_key"]
            assert (
                client.put(
                    PATH, json=dict(candidate, revision=4, role="reasoning")
                ).status_code
                == 409
            )


def test_reviewer_override_save_restart_and_reset(tmp_path: Path, provider) -> None:
    from auto_ontology.utils.llm_invoke import get_llm_client, get_sql_reviewer_client
    from py_ontology import _runtime

    url, calls = provider
    generator = ModelEndpoint(
        "https://api.deepseek.com", "primary", "generator-key", "enabled"
    )
    settings = load_settings(
        environ={}, reasoning=generator, non_reasoning=ModelEndpoint(url, "secondary")
    )
    candidate = dict(
        role="reviewer", revision=0, model="judge", endpoint=url, api_key="review-key"
    )
    with open_storage(tmp_path), TestClient(create_app(settings=settings)) as client:
        bootstrap(OWNER, PASSWORD)
        login(client)
        inherited = client.get(PATH).json()["roles"]["reviewer"]
        assert inherited == dict(
            enabled=False,
            managed=False,
            has_key=False,
            model="primary",
            endpoint=generator.endpoint,
            thinking="enabled",
        )
        assert client.post(PATH + "/test", json=candidate).status_code == 200
        assert client.get(PATH).json()["revision"] == 0
        result = client.put(PATH, json=candidate)
        assert result.status_code == 200
        assert result.json()["roles"]["reviewer"]["has_key"]
        assert "review-key" not in result.text and "generator-key" not in result.text
        assert calls == [("/v1/chat/completions", "Bearer review-key")] * 2
        assert client.put(PATH, json=candidate).status_code == 409
        candidate.pop("api_key")
        candidate["revision"] = 1
        assert client.post(PATH + "/test", json=candidate).status_code == 200
        assert calls[-1][1] == "Bearer review-key"
        bad = dict(candidate, endpoint=url + "/other", model="broken")
        failed = client.put(PATH, json=bad)
        assert failed.status_code == 422 and "private-error" not in failed.text
        assert calls[-1][1] is None
        assert client.get(PATH).json()["revision"] == 1
        login(client, invite_viewer(client))
        assert client.put(PATH, json=candidate).status_code == 403

    reset = dict(role="reviewer", revision=1, enabled=False)
    with open_storage(tmp_path):
        startup = load_settings(environ={}, reviewer=ModelEndpoint(url, "startup"))
        with TestClient(create_app(settings=startup)) as client:
            login(client)
            role = client.get(PATH).json()["roles"]["reviewer"]
            assert (
                role["managed"] and role["model"] == "startup" and not role["has_key"]
            )
            assert client.put(PATH, json=reset).status_code == 409
        with TestClient(create_app(settings=settings)) as client:
            login(client)
            assert client.get(PATH).json()["roles"]["reviewer"]["model"] == "judge"
            try:
                _runtime.install(_runtime.Models.resolve(settings))
                generator_client = get_llm_client()
                reviewer = get_sql_reviewer_client(generator_client)
                assert reviewer.invoke("test").content == "ok"
                assert calls[-1][1] == "Bearer review-key"
                count = len(calls)
                result = client.put(PATH, json=reset)
                assert result.json()["roles"]["reviewer"] == inherited
                assert len(calls) == count
                _runtime.install(_runtime.Models.resolve(settings))
                assert get_sql_reviewer_client(generator_client) is generator_client
            finally:
                _runtime.install(_runtime.Models())
    with open_storage(tmp_path):
        assert _runtime.Models.resolve(settings).reviewer is None


def test_local_clients_follow_the_worker_snapshot(tmp_path: Path, provider) -> None:
    from py_ontology import _runtime
    from auto_ontology.utils.llm_invoke import (
        get_llm_client,
        get_non_reasoning_llm_client,
    )
    from auto_ontology.utils.rerank import get_rerank_kwargs

    url, calls = provider
    with open_storage(tmp_path):
        settings = load_settings(
            environ={},
            reasoning=ModelEndpoint(url + "/chat/completions", "local"),
            rerank=ModelEndpoint(url, "rank"),
        )
        try:
            _runtime.install(_runtime.Models.resolve(settings))
            assert not get_rerank_kwargs()
            assert get_non_reasoning_llm_client().invoke("test").content == "ok"
            _runtime.install(
                _runtime.Models(2, reasoning=ModelEndpoint(url, "other", "abc"))
            )
            assert get_llm_client().invoke("test").content == "ok"
            assert calls == [
                ("/v1/chat/completions", None),
                ("/v1/chat/completions", "Bearer abc"),
            ]
        finally:
            _runtime.install(_runtime.Models())
