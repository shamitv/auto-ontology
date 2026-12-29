# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the standalone browser boundary against a private on-disk store."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from auto_ontology.dal.application import users
from auto_ontology.dal.session import store
from py_ontology._server import create_app
from py_ontology._storage import open_storage
from py_ontology.web.accounts import authenticate, bootstrap

OWNER = "owner@example.org"
PASSWORD = "correct horse battery"


def test_provision_once(tmp_path: Path) -> None:
    with open_storage(tmp_path):
        assert not bootstrap(None, None)
        with pytest.raises(ValueError):
            bootstrap(OWNER, "short")
        assert bootstrap(OWNER, PASSWORD)
    with open_storage(tmp_path):
        assert bootstrap("other@example.org", "second password")
        assert bootstrap(None, None)
        (account,) = store().query_read(select(users))
        assert account["email"] == OWNER
        assert account["password_hash"].startswith("$argon2id$")
        assert authenticate(OWNER, PASSWORD)[0]["role"] == "admin"


def login(client: TestClient, email: str = OWNER, password: str = PASSWORD) -> str:
    result = client.post(
        "/api/auth/sign-in/email", json={"email": email, "password": password}
    )
    assert result.status_code == 200, result.text
    assert "HttpOnly" in result.headers["set-cookie"]
    client.headers["X-CSRF-Token"] = result.json()["csrf_token"]
    return result.json()["user"]["id"]


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    with open_storage(tmp_path):
        bootstrap(OWNER, PASSWORD)
        with TestClient(create_app()) as c:
            yield c


def test_entity_coverage_uses_authenticated_chat_access(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from auto_ontology.server.metadata import service

    path = "/api/question-entity-coverage"
    payload = {"question": "Tracks?", "max_distance": 0.35}
    grade = Mock(return_value={"coverage": 0.5, "candidates": [{"term": "Track"}]})
    monkeypatch.setattr(service, "entity_coverage", grade)
    assert client.post(path, json=payload).status_code == 401
    login(client)
    csrf = client.headers.pop("X-CSRF-Token")
    assert client.post(path, json=payload).status_code == 403
    client.headers["X-CSRF-Token"] = csrf
    assert client.post(path, json={}).status_code == 422
    assert client.post(path, json={**payload, "max_distance": 0}).status_code == 422
    grade.assert_not_called()
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    grade.assert_called_once_with("Tracks?", max_distance=0.35)
    data = response.json()["data"]
    assert data["coverage"] == 0.5
    assert data["candidates"][0]["term"] == "Track"
    grade.side_effect = service.PredictionFlowError("No match")
    assert client.post(path, json=payload).status_code == 422


def test_boundary(client: TestClient) -> None:
    from datetime import UTC, datetime

    from auto_ontology.dal.application import sessions
    from py_ontology.web.security import COOKIE

    session = "/api/auth/session"
    assert (
        client.get(session, headers={"x-auto-ontology-user-id": "forged"}).status_code
        == 401
    )
    assert client.get(session, headers={"Host": "foreign.example"}).status_code == 403
    assert (
        client.get(session, headers={"Origin": "https://foreign.example"}).status_code
        == 403
    )
    assert client.post("/api/auth/sign-up/email").status_code == 404
    uid = login(client)
    result = client.get(session, headers={"x-auto-ontology-user-id": "forged"})
    assert result.json()["user"]["id"] == uid
    assert "no-store" in result.headers["cache-control"]
    csrf = client.headers.pop("X-CSRF-Token")
    assert client.post("/api/auth/sign-out").status_code == 403
    client.headers["X-CSRF-Token"] = csrf
    secret = client.cookies[COOKIE]
    assert client.post("/api/auth/sign-out").status_code == 200
    client.cookies.set(COOKIE, secret)
    assert client.get(session).status_code == 401
    client.cookies.clear()
    login(client)
    store().query_write(sessions.update().values(expires_at=datetime.now(UTC)))
    assert client.get(session).status_code == 401


def test_origin_on_default_http_port(tmp_path: Path) -> None:
    # Browsers omit port 80 in the Host and Origin headers on an HTTP listener.
    origin = "http://127.0.0.1"
    with (
        open_storage(tmp_path),
        TestClient(create_app("127.0.0.1:80"), base_url=origin) as client,
    ):
        endpoint = "/api/health/live"
        assert client.get(endpoint, headers={"Origin": origin}).status_code == 200
        assert (
            client.get(endpoint, headers={"Origin": origin + ":81"}).status_code == 403
        )
        assert client.get(endpoint, headers={"Host": "127.0.0.1:81"}).status_code == 403


def test_throttle(client: TestClient) -> None:
    for i in range(7):
        response = client.post(
            "/api/auth/sign-in/email", json={"email": OWNER, "password": "invalid"}
        )
        assert response.status_code == (401 if i < 6 else 429)


def test_tokens(client: TestClient) -> None:
    login(client)
    result = client.post("/api/api-tokens", json={"name": "demo", "expires_in_days": 1})
    assert result.status_code == 201
    data = result.json()
    assert data["token"] not in client.get("/api/api-tokens").text
    headers = {"x-api-key": data["token"]}
    assert client.get("/api/api-tokens", headers=headers).status_code == 403
    assert client.delete("/api/api-tokens/" + data["id"]).status_code == 200
    assert client.get("/api/api-tokens", headers=headers).status_code == 401


def invite_viewer(client: TestClient) -> str:
    email = "viewer@example.org"
    created = client.post("/api/invitations", json={"email": email})
    assert created.status_code == 201, created.text
    token = created.json()["url"].split("/")[-1]
    assert token not in client.get("/api/invitations").text
    path = f"/api/invitations/{token}/accept"
    assert client.post(path, json={"password": PASSWORD}).status_code == 200
    assert client.post(path, json={"password": PASSWORD}).status_code == 400
    return email


def test_admin_and_reset(client: TestClient) -> None:
    from auto_ontology.dal import groups

    owner = login(client)
    path = "/api/users/" + owner
    for update in ({"role": "viewer"}, {"banned": True}):
        assert client.patch(path, json=update).status_code == 409
    assert client.delete(path).status_code == 409
    viewer = invite_viewer(client)
    with TestClient(client.app) as other:
        user_id = login(other, viewer)
        groups.create_group(
            name="team",
            role="admin",
            color="#ffcc33",
            description=None,
            user_ids=[user_id],
        )
        assert other.get("/api/users").status_code == 403
        assert other.post("/api/invitations", json={}).status_code == 403
        assert other.delete(path).status_code == 403
        assert "password_hash" not in client.get("/api/users").text
        assert (
            other.patch(
                "/api/auth/profile", json={"name": "Viewer", "birthday": "2000-01-01"}
            ).json()["name"]
            == "Viewer"
        )
        assert (
            other.patch("/api/auth/profile", json={"role": "admin"}).status_code == 422
        )
        reset = client.post("/api/invitations/reset", json={"userId": user_id}).json()
        link = "/api/invitations/" + reset["url"].split("/")[-1] + "/accept"
        assert (
            other.post(link, json={"password": "new test password"}).status_code == 200
        )
        assert other.get("/api/auth/session").status_code == 401
        login(other, viewer, "new test password")
        assert (
            client.patch("/api/users/" + user_id, json={"banned": True}).status_code
            == 200
        )
        assert other.get("/api/auth/session").status_code == 401
        assert (
            other.post(
                "/api/auth/sign-in/email",
                json={"email": viewer, "password": "new test password"},
            ).status_code
            == 401
        )


def test_settings(client: TestClient) -> None:
    from auto_ontology.server.chat import settings_dal
    from auto_ontology.dal.application import configurations
    from auto_ontology.infra import feature_flags as flags

    login(client)
    base = "/api/configurations/"
    for key in (
        "semantic-compilation",
        "visualization",
        "pii-detection",
        "distinct-value-probing",
    ):
        assert client.put(base + key, json={"enabled": True}).status_code == 200
        assert client.get(base + key).json() == {"enabled": True}
    assert store().query_read(
        select(configurations).where(configurations.c.key == "pending_semantic_compile")
    )
    assert (
        client.put(
            base + "feature-flags", json={"key": "unknown", "enabled": True}
        ).status_code
        == 400
    )
    assert (
        client.put(base + "sql-query-timeout", json={"seconds": 36}).status_code == 200
    )
    assert flags.get_sql_query_timeout_seconds() == 36
    assert (
        client.put(base + "sql-query-timeout", json={"seconds": -1}).status_code == 422
    )
    assert client.get(base + "feature-flags").json()["flags"]
    for key in ("app_conversation_enabled", "slack_conversation_enabled"):
        response = client.put(
            base + "feature-flags", json={"key": key, "enabled": True}
        )
        assert response.status_code == 400
        assert "requires the server ingestion service" in response.text
        assert (
            client.put(
                base + "feature-flags", json={"key": key, "enabled": False}
            ).status_code
            == 200
        )
    assert (
        client.post("/api/custom-prompts", json={"content": "prefer dates"}).status_code
        == 201
    )
    assert "prefer dates" in settings_dal.fetch_custom_prompts()
    assert (
        client.post(
            "/api/acronyms", json={"name": "ABC", "description": "an example"}
        ).status_code
        == 201
    )
    assert client.get("/api/acronyms?name=ABC").json() == {"exists": True}
    assert settings_dal.fetch_acronyms()[0]["name"] == "ABC"
    viewer = invite_viewer(client)
    login(client, viewer)
    assert client.get("/api/custom-prompts").status_code == 200
    assert client.post("/api/custom-prompts", json={}).status_code == 403
    assert client.get(base + "feature-flags").status_code == 403


def test_chat_isolation(client: TestClient) -> None:
    login(client)
    viewer = invite_viewer(client)
    created = client.post("/api/conversations", json={"title": "private"}).json()
    cid = created["id"]
    path = "/api/conversations/" + cid
    message = {"content": "hello", "role": "user"}
    assert (
        client.post(
            path + "/messages", json={**message, "target_db": "forged"}
        ).status_code
        == 422
    )
    assert client.post(path + "/messages", json=message).status_code == 201
    assert client.get(path).json()["messages"][0]["content"] == "hello"
    assert "[DONE]" in client.get("/api/chat/watch?conversation_id=" + cid).text
    login(client, viewer)
    assert client.get("/api/conversations").json() == []
    assert client.get(path).status_code == 404
    assert client.post(path + "/messages", json=message).status_code == 404
    assert client.patch(path, json={"title": "other"}).status_code == 404
    assert client.delete(path).status_code == 403
    assert client.get("/api/chat/watch?conversation_id=" + cid).status_code == 404
    assert client.post("/api/chat/cancel?conversation_id=" + cid).status_code == 404
    assert (
        client.post(
            "/api/chat/completions", json={"question": "what", "conversation_id": cid}
        ).status_code
        == 404
    )


def test_chat_events(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.server.chat import router
    from unittest.mock import Mock
    from uuid import uuid4

    login(client)
    monkeypatch.setattr(router, "semantic_layer_calculated", lambda: True)
    monkeypatch.setattr(router, "_build_charts_event", lambda *a: None)
    pool = Mock()
    client.app.state.chat_pool = pool
    worker = pool.acquire.return_value
    worker.events.return_value = iter(
        [
            {"type": "sql", "sql": "SELECT 1"},
            {"type": "result", "answer": {"response": "one"}, "target_db": "music"},
        ]
    )
    cid = str(uuid4())
    result = client.post(
        "/api/chat/completions",
        json={"question": "count", "conversation_id": cid},
        headers={"x-auto-ontology-source": "forged"},
    )
    assert result.status_code == 200
    assert result.headers["content-type"].startswith("text/event-stream")
    assert (
        result.text.index("SELECT 1")
        < result.text.index("one")
        < result.text.index("[DONE]")
    )
    history = client.get("/api/conversations/" + cid).json()["messages"]
    assert [m["content"] for m in history] == ["count", "one"]
    assert [m["target_db"] for m in history] == [None, "music"]
    event = client.get("/api/analytics").json()["data"][0]
    assert event["source"] == "app" and event["user"]["email"] == OWNER
    assert worker.submit.call_args.kwargs["subject_token"] is None


def test_active_cancel(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from auto_ontology.server.chat import router
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from unittest.mock import Mock
    from uuid import uuid4
    from collections.abc import Iterator
    from typing import Any

    login(client)
    viewer = invite_viewer(client)
    started, stop = Event(), Event()

    def events() -> Iterator[dict[str, Any]]:
        yield {"type": "step", "node": "running"}
        started.set()
        assert stop.wait(10)

    monkeypatch.setattr(router, "semantic_layer_calculated", lambda: True)
    pool = Mock()
    client.app.state.chat_pool = pool
    pool.acquire.return_value.events.side_effect = events
    pool.replace.side_effect = lambda worker: stop.set()
    cid = str(uuid4())
    suffix = "?conversation_id=" + cid
    with TestClient(client.app) as other, ThreadPoolExecutor(2) as threads:
        login(other, viewer)
        future = threads.submit(
            client.post,
            "/api/chat/completions",
            json={"question": "why", "conversation_id": cid},
        )
        try:
            assert started.wait(8)
            assert other.get("/api/chat/watch" + suffix).status_code == 404
            assert other.post("/api/chat/cancel" + suffix).status_code == 404
            assert not stop.is_set()
            assert client.post("/api/chat/cancel" + suffix).json() == {
                "cancelled": True
            }
            assert "[DONE]" in future.result(timeout=5).text
            pool.replace.assert_called_once()
        finally:
            stop.set()


def test_registry_and_anonymous_coverage(client: TestClient) -> None:
    import re
    from py_ontology.web.security import POLICY, ProtectedRoute

    assert all(isinstance(r, ProtectedRoute) for r in client.app.routes)
    exposed = {f"{next(iter(r.methods))} {r.path}" for r in client.app.routes}
    assert exposed == set(POLICY)
    with pytest.raises(RuntimeError, match="Missing access policy"):
        client.app.get("/api/accident")(lambda: None)
    for key, permission in POLICY.items():
        if permission == "public":
            continue
        method, path = key.split()
        result = client.request(
            method,
            re.sub(r"\{[^}]+\}", "unknown", path),
            headers={"x-auto-ontology-user-id": "forged"},
        )
        assert result.status_code == 401, (key, result.status_code)
    assert client.post("/api/semantic-compilation/trigger").status_code == 404
    assert client.get("/api/sso-providers").status_code == 404


def test_startup_credentials_are_removed_from_web_state() -> None:
    from py_ontology.config import load_settings

    app = create_app(
        settings=load_settings(
            environ={},
            admin_email=OWNER,
            admin_password=PASSWORD,
            sources=["postgresql://bob:private-secret@example.org/warehouse"],
        )
    )
    assert app.state.settings.admin_password is app.state.settings.admin_email is None
    assert app.state.settings.sources == ("postgresql://***",)
    assert app.state.source_labels == ["postgresql://***"]


def test_catalog_and_source_redaction(client: TestClient) -> None:
    from py_ontology.web.sources import labels

    login(client)
    assert client.get("/api/datasources/dbs").status_code == 200
    assert client.get("/api/semantic-compilation/status").status_code == 200
    assert client.get("/api/groups").status_code == 200
    import sqlite3
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        db = Path(folder) / "warehouse.sqlite"
        sqlite3.connect(db).close()
        descriptor = {"database": "warehouse", "type": "sqlite", "path": str(db)}
        denied = client.post(
            "/api/connections",
            json={"connection": {**descriptor, "password": "private-secret"}},
        )
        assert denied.status_code == 422
        assert "private-secret" not in denied.text
        assert (
            client.post("/api/connections", json={"connection": descriptor}).status_code
            == 201
        )
        assert client.get("/api/connections").json()["count"] == 1
        assert client.delete("/api/connections/warehouse").status_code == 200
    client.app.state.source_labels = labels(
        ("postgresql://bob:private-secret@example.org/warehouse?key=value",)
    )
    assert client.get("/api/connections/env").json()["data"] == ["postgresql://***"]
    assert (
        client.post("/api/connections", json={"connection": descriptor}).status_code
        == 409
    )
    login(client, invite_viewer(client))
    assert client.get("/api/connections").status_code == 200
    assert client.get("/api/datasources/dbs").status_code == 200
    for method, path in (
        ("POST", "/api/connections"),
        ("GET", "/api/groups"),
        ("POST", "/api/model/import"),
        ("GET", "/api/analytics"),
    ):
        assert client.request(method, path).status_code == 403


def test_author_enrichment_and_upload(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from auto_ontology.server.conversation_uploads import service
    from auto_ontology.server.model_interchange import service as models
    from datetime import datetime, UTC
    from unittest.mock import Mock

    user_id = login(client)
    forged = {"x-auto-ontology-user-id": "forged"}
    created = client.post("/api/tags", json={"name": "Books"}, headers=forged)
    assert created.json()["data"]["created_by_user"]["id"] == user_id
    assert "created_by_user" not in client.get("/api/tags").json()["data"][0]
    assert (
        client.get("/api/tags?authors=1").json()["data"][0]["created_by_user"]["email"]
        == OWNER
    )
    raw = b'{"messages":[]}\r\n\x00\xff'
    upload = Mock(
        return_value=dict(
            id="1",
            conversation_id="c",
            database_name="memory",
            status="ingested",
            turns=1,
            file_name="original.json",
            size_bytes=len(raw),
            uploaded_by=user_id,
            uploaded_at=datetime.now(UTC),
        )
    )
    monkeypatch.setattr(service, "upload_conversation", upload)
    result = client.post(
        "/api/conversation-uploads",
        headers=forged,
        files={"file": ("original.json", raw, "application/json")},
    )
    assert result.status_code == 201, result.text
    assert (
        upload.call_args.kwargs["raw"] == raw
        and upload.call_args.kwargs["uploaded_by"] == user_id
    )
    assert result.json()["data"]["uploaded_by_user"]["email"] == OWNER
    attachment = b"PK\x00\xff"
    monkeypatch.setattr(models, "export_ossie_documents", lambda body: attachment)
    download = client.post(
        "/api/model/export", json={"format": "ossie", "include_ontology": True}
    )
    assert download.content == attachment
    assert "ossie-model.zip" in download.headers["content-disposition"]
    login(client, invite_viewer(client))
    assert "created_by_user" not in client.get("/api/tags?authors=1").json()["data"][0]
    assert (
        client.post(
            "/api/conversation-uploads", files={"file": ("original.json", raw)}
        ).status_code
        == 403
    )
    upload.assert_called_once()


def test_token_rechecks_owner_and_expiry(client: TestClient) -> None:
    from auto_ontology.dal.application import tokens
    from datetime import datetime, UTC

    login(client)
    uid = client.post(
        "/api/users",
        json={
            "email": "second@example.org",
            "password": PASSWORD,
            "name": "Second",
            "role": "admin",
        },
    ).json()["id"]
    with TestClient(client.app) as other:
        login(other, "second@example.org")
        issued = other.post(
            "/api/api-tokens", json={"name": "tool", "expires_in_days": 1}
        ).json()
        key = issued["token"]
        headers = {"authorization": "Bearer " + key}
        assert client.get("/api/groups", headers=headers).status_code == 200
        assert client.get("/api/users", headers=headers).status_code == 403
        assert client.delete("/api/api-tokens/" + issued["id"]).status_code == 404
        assert (
            client.patch("/api/users/" + uid, json={"role": "viewer"}).status_code
            == 200
        )
        assert client.get("/api/groups", headers=headers).status_code == 403
        assert client.get("/api/datasources/dbs", headers=headers).status_code == 200
        assert other.get("/api/groups").status_code == 403
        store().query_write(tokens.update().values(expires_at=datetime.now(UTC)))
        assert client.get("/api/datasources/dbs", headers=headers).status_code == 401
        assert key not in str(store().query_read(select(tokens)))


def test_credentials_and_private_failures(client: TestClient) -> None:
    login(client)
    secret = "other user password"
    response = client.post(
        "/api/auth/change-password",
        json={"password": secret, "current_password": "wrong"},
    )
    assert response.status_code == 403 and secret not in response.text
    assert (
        client.post(
            "/api/auth/change-password",
            json={"password": secret, "current_password": PASSWORD},
        ).status_code
        == 200
    )
    assert client.get("/api/auth/session").status_code == 401
    login(client, OWNER, secret)
    bad = client.post("/api/auth/sign-in/email", json={"password": secret})
    assert bad.status_code == 422 and secret not in bad.text
    assert (
        client.post("/api/auth/sign-out", headers={"origin": "null"}).status_code == 403
    )
    assert (
        client.post("/api/auth/sign-out", headers={"X-CSRF-Token": "wrong"}).status_code
        == 403
    )
    assert client.get("/api/auth/session").status_code == 200
    assert (
        client.get(
            "/api/health", headers={"origin": "https://malicious.invalid"}
        ).status_code
        == 403
    )


def test_invitation_metadata_and_expiry(client: TestClient) -> None:
    from datetime import UTC, datetime
    from auto_ontology.dal.application import invitations

    login(client)
    email = "new@example.org"
    info = {"email": email, "name": "Ada", "role": "viewer"}
    issued = client.post("/api/invitations", json=info).json()
    token = issued["url"].split("/")[-1]
    store().query_write(invitations.update().values(expires_at=datetime.now(UTC)))
    pending = client.get("/api/invitations").json()["invitations"][0]
    assert (
        pending["status"] == "expired"
        and pending["name"] == "Ada"
        and pending["url"] is None
    )
    assert (
        client.post(
            "/api/invitations/" + token + "/accept", json={"password": PASSWORD}
        ).status_code
        == 400
    )
    assert client.delete("/api/invitations/" + pending["id"]).status_code == 200
    issued = client.post("/api/invitations", json=info).json()
    token = issued["url"].split("/")[-1]
    assert (
        client.post(
            "/api/invitations/" + token + "/accept", json={"password": PASSWORD}
        ).status_code
        == 200
    )
    login(client, email)
    assert client.get("/api/auth/session").json()["user"]["name"] == "Ada"
