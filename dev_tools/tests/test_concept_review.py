# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Review concepts through the protected standalone API on a new local store."""

from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store
from dev_tools.tests.test_documentation_pipeline import _describe, _seed
from dev_tools.tests.test_local_jobs import settings
from dev_tools.tests.test_local_web import OWNER, PASSWORD, invite_viewer, login
from py_ontology import _jobs
from py_ontology._server import create_app
from py_ontology._storage import open_storage
from py_ontology.documentation import pipeline, policy
from py_ontology.web import accounts

API = "/api/documentation/concepts"


def test_concept_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "station.sqlite"
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    config = settings(directory, "sqlite://" + str(source))
    scope = {"database_name": "station"}
    with (
        open_storage(directory),
        closing(_jobs.Coordinator(config)) as jobs,
        TestClient(create_app(settings=config)) as client,
    ):
        _seed(source)
        jobs.load()
        client.app.state.coordinator = jobs
        accounts.bootstrap(OWNER, PASSWORD)
        assert client.get(API, params=scope).status_code == 401
        login(client)
        viewer = invite_viewer(client)
        job = jobs.jobs["station"]
        monkeypatch.setattr(pipeline.review, "describe", _describe)
        with closing(job.source.open()) as db:
            pipeline.generate(db, policy.Policy(True, False, "revision"))
        job.stage = "complete"
        result = client.get(API, params=scope)
        assert result.status_code == 200, result.text
        [draft] = result.json()["items"]
        detail = API + "/" + draft["id"]
        assert client.get(detail, params=scope).json() == draft
        assert not draft["published"]
        payload = dict(
            **scope,
            **{k: draft[k] for k in ("id", "version", "published_version")},
            reason="A private decision",
            action="approve",
        )
        login(client, viewer)
        assert client.get(API, params=scope).json() == {"items": []}
        assert client.get(detail, params=scope).status_code == 404
        assert client.get(detail + "/history", params=scope).status_code == 403
        assert client.post(API + "/decision", json=payload).status_code == 403
        login(client)
        assert (
            client.post(
                API + "/decision", json=dict(payload, name="forged")
            ).status_code
            == 422
        )
        assert client.post(API + "/decision", json=payload).status_code == 200
        assert job.stage == "complete"
        assert client.post(API + "/decision", json=payload).status_code == 409
        assert len(client.get(detail + "/history", params=scope).json()["items"]) == 2
        login(client, viewer)
        public = client.get(detail, params=scope)
        assert public.json() == {"id": draft["id"], "published": draft["proposed"]}
        assert "A private decision" not in public.text
        store().query_write(
            s.zone.insert().values(id="hidden", name="private", enabled=True)
        )
        for url in (API, detail):
            response = client.get(url, params=scope)
            assert response.status_code == 404 and "items" not in response.text
