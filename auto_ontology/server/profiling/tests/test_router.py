# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""End-to-end FastAPI contracts over a disposable catalog and PostgreSQL source."""

from collections.abc import Iterator
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from auto_ontology.ingestion_service import profiling_jobs as jobs
from auto_ontology.ingestion_service.tests.conftest import source as source
from auto_ontology.ingestion_service.tests.test_discovery import shipment_fixture
from auto_ontology.ingestion_service.tests.test_profiling_jobs import tables as tables
from auto_ontology.server.identity import INTERNAL_USER_HEADER
from auto_ontology.server.profiling import router

BASE = "/api/profiling"
ADMIN = {INTERNAL_USER_HEADER: "operator"}
VIEWER = {INTERNAL_USER_HEADER: "reader"}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    roles = {"operator": "admin", "other": "admin", "reader": "viewer"}
    monkeypatch.setattr(router, "get_user_role", roles.get)
    app = FastAPI()
    app.include_router(router.router, prefix="/api")
    with TestClient(app) as api:
        yield api


def test_gateway_identity_and_permissions(client: TestClient) -> None:
    url = BASE + "/tables/id"
    assert client.get(url).status_code == 401
    assert client.get(url, headers={INTERNAL_USER_HEADER: "removed"}).status_code == 403
    client.headers.update(VIEWER)
    for path in ("/settings", "/inputs?table_id=id", "/runs/id"):
        assert client.get(BASE + path).status_code == 403
    assert client.put(BASE + "/settings", json={}).status_code == 403
    for path in (
        "/runs",
        "/discovery_runs",
        "/runs/id/cancel",
        "/hypotheses/id/definition_preview",
        "/hypotheses/id/reviews",
        "/constraints/preview",
        "/constraints/reviews",
        "/constraints/publications",
    ):
        assert client.post(BASE + path, json={}).status_code == 403


def test_constraint_identity_and_privacy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = BASE + "/constraints"
    assert client.get(url, params={"table_id": "t"}).status_code == 401
    calls = []

    def inspect(
        table_id: str, *, zone_ids: list[str] | None, admin: bool
    ) -> tuple[list, list]:
        calls.append((table_id, zone_ids, admin))
        return [], []

    monkeypatch.setattr(router.service, "inspect_constraints", inspect)
    monkeypatch.setattr(router.integration, "viewer_zones", lambda: ["permitted"])
    monkeypatch.delenv("ENABLE_SEMANTIC_CONSTRAINTS", raising=False)
    result = client.get(
        url, params={"table_id": "t", "zone_ids": "all"}, headers=VIEWER
    )
    assert result.json() == dict(enabled=False, candidates=[], constraints=[])
    assert "no-store" in result.headers["Cache-Control"]
    monkeypatch.setenv("ENABLE_SEMANTIC_CONSTRAINTS", "true")
    assert client.get(url, params={"table_id": "t"}, headers=ADMIN).json()["enabled"]
    assert calls == [("t", ["permitted"], False), ("t", None, True)]

    def conflict(body: router.constraints.ConstraintPublication, *, actor: str) -> None:
        assert actor == "operator"
        raise router.constraints.Conflict("canary")

    monkeypatch.setattr(router.service, "publish", conflict)
    payload = dict(id="c", version="v", action="activate")
    result = client.post(url + "/publications", json=payload, headers=ADMIN)
    assert result.status_code == 409 and "canary" not in result.text
    result = client.post(
        url + "/publications", json={**payload, "actor": "canary"}, headers=ADMIN
    )
    assert result.status_code == 422 and "canary" not in result.text


def test_sanitized_errors(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    client.headers.update(ADMIN)
    invalid = client.post(
        BASE + "/runs",
        json={"table_ids": [], "sql": "private-canary", "requester": "other"},
    )
    assert invalid.status_code == 422 and "private-canary" not in invalid.text
    malformed = client.post(
        BASE + "/runs",
        content='{"private-canary"',
        headers={"Content-Type": "application/json"},
    )
    assert malformed.status_code == 422 and "private-canary" not in malformed.text

    def unavailable() -> dict:
        raise RuntimeError("private-canary")

    monkeypatch.setattr(jobs, "settings", unavailable)
    failure = client.get(BASE + "/settings")
    assert failure.status_code == 503 and "private-canary" not in failure.text


def _enable(client: TestClient) -> None:
    client.headers.update(ADMIN)
    url = BASE + "/settings"
    values = client.get(url).json()
    assert not values["profiling_enabled"]
    values.update(profiling_enabled=True, item_timeout_s=60)
    assert client.put(url, json=values | {"statement_budget": 101}).status_code == 422
    assert client.put(url, json=values).json() == values
    assert client.get(url).json() == values


def _process(run_id: str) -> None:
    job = jobs._next_job()
    assert job and job["id"] == run_id and job["requester"] == "operator"
    jobs._execute(job)


def test_manual_scan_and_cancelled_refresh(
    client: TestClient, tables: dict[str, str]
) -> None:
    tid = tables["parent"]
    url = BASE + "/tables/" + tid
    runs = BASE + "/runs"
    request = {"table_ids": [tid]}
    assert client.post(runs, json=request, headers=ADMIN).status_code == 422
    _enable(client)
    assert client.get(runs + "/missing").status_code == 404
    assert client.get(url).json()["profile"] is None
    view = client.get(BASE + "/tables/" + tables["excluded"])
    assert view.json()["unavailable_reason"] == "unsupported_table"
    (candidate,) = client.get(BASE + "/inputs", params={"table_id": tid}).json()
    assert candidate["id"] == tid and {c["name"] for c in candidate["columns"]} == {
        "a",
        "b",
    }
    first = client.post(runs, json=request)
    assert first.status_code == 202
    rid = first.json()["run_id"]
    queued = client.get(runs + "/" + rid).json()
    assert queued["status"] == "queued" and queued["mode"] == "sampled"
    assert queued["table_names"][tid] == "public.parent"
    assert queued["schema_ids"][tid] == candidate["schema_id"]
    _process(rid)
    assert client.get(runs + "/" + rid).json()["items"][0]["status"] == "succeeded"
    prior = client.get(url).json()["profile"]
    assert prior["row_count"] == 1 and prior["snapshot_at"]
    denied = client.post(BASE + "/discovery_runs", json={**request, "profile_id": rid})
    assert denied.status_code == 422
    retry = client.post(runs, json=request | {"mode": "full"}).json()["run_id"]
    cancel = f"{runs}/{retry}/cancel"
    assert client.post(cancel, headers=VIEWER).status_code == 403
    assert client.post(cancel).json()["status"] == "cancelled"
    client.headers.update(VIEWER)
    current = client.get(url)
    assert current.headers["cache-control"] == "private, no-store"
    assert current.json()["profile"]["snapshot_at"] == prior["snapshot_at"]
    assert current.json()["latest_attempt"]["status"] == "cancelled"
    assert current.json()["columns"][0]["withheld"]
    assert [row["status"] for row in client.get(url + "/history").json()] == [
        "cancelled",
        "succeeded",
    ]
    assert client.get(url + "/relationships").json() == []


def test_requester_can_stop_work_after_scope_change(
    client: TestClient, tables: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable(client)
    ids = [tables["parent"], tables["child"]]
    rid = client.post(BASE + "/runs", json={"table_ids": ids}).json()["run_id"]
    path = BASE + "/runs/" + rid
    monkeypatch.setattr(router.profiling, "pii_tagged_column_ids", set)
    denied = client.post(path + "/cancel", headers={INTERNAL_USER_HEADER: "other"})
    assert denied.status_code == 404
    assert jobs.run_info(rid)["status"] == "queued"
    progress = client.get(path).json()
    assert not progress["items"] and not progress["table_names"]
    cancelled = client.post(path + "/cancel").json()
    assert cancelled["status"] == jobs.run_info(rid)["status"] == "cancelled"
    assert cancelled["database_id"] is None and not cancelled["table_ids"]
    assert not cancelled["items"] and not cancelled["schema_ids"]


@pytest.mark.usefixtures("tables")
def test_typed_discovery_and_approval(
    client: TestClient, source: PostgresDatabase
) -> None:
    _enable(client)
    fixture, check = shipment_fixture(source)
    selected = [check.left.table, check.right.table, check.population.table]
    body = {
        "profile_id": fixture.profile,
        "table_ids": selected,
        "checks": [check.model_dump(mode="json")],
    }
    scheduled = client.post(BASE + "/discovery_runs", json=body)
    assert scheduled.status_code == 202
    rid = scheduled.json()["run_id"]
    _process(rid)
    run = client.get(BASE + "/runs/" + rid).json()
    assert run["status"] == "succeeded" and run["kind"] == "discovery"
    assert run["items"][0]["kind"] == "experiment"
    assert run["items"][0]["statements"] > 0
    assert "request" not in run["items"][0]
    listing = BASE + "/hypotheses"
    (winner,) = client.get(listing, params={"run_id": rid, "scope": "supported"}).json()
    path = listing + "/" + winner["id"]
    term = store().query_write(
        s.term.insert().values(name=str(uuid4())).returning(s.term.c.id)
    )[0]["id"]
    try:
        store().query_write(
            s.table__term.insert().values(term_id=term, table_id=check.left.table)
        )
        evidence = client.get(path + "/evidence").json()
        binding = dict(
            term_id=term, question="Pending updates", version=evidence["version"]
        )
        preview = client.post(path + "/definition_preview", json=binding)
        assert preview.status_code == 200
        decision = dict(
            version=evidence["version"],
            action="approve",
            rationale="review-canary",
            definition_hash=preview.json()["definition_hash"],
            binding=binding,
        )
        reviews = path + "/reviews"
        assert client.post(reviews, json=decision, headers=VIEWER).status_code == 403
        stale = client.post(reviews, json=decision | {"version": "0" * 64})
        assert stale.status_code == 409
        receipt = client.post(reviews, json=decision)
        assert receipt.status_code == 201
        assert receipt.json()["definition_hash"] == decision["definition_hash"]
        assert client.post(reviews, json=decision).status_code == 409
        after = client.get(path + "/evidence").json()
        assert after["reviews"][0]["reviewer"] == "operator"
        assert after["publication_status"] is None
        viewer = client.get(path + "/evidence", headers=VIEWER)
        assert viewer.status_code == 200 and "review-canary" not in viewer.text
        assert not viewer.json()["definitions"] and not viewer.json()["terms"]
    finally:
        store().query_write(s.term.delete().where(s.term.c.id == term))
