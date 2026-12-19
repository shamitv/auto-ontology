# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Test an opt-in worker and private decisions against a standalone store."""

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from auto_ontology.dal import documentation as dal, schema as s
from auto_ontology.dal.session import store
from dev_tools.tests.test_local_jobs import settings
from dev_tools.tests.test_local_web import OWNER, PASSWORD, login, invite_viewer
from py_ontology import _jobs
from py_ontology._server import create_app
from py_ontology._storage import open_storage
from py_ontology.documentation import pipeline, policy
from py_ontology.web import accounts

API = "/api/documentation"


def _seed(path: Path) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            "create table point(code); insert into point values ('observation-one');"
        )
    save = store().query_write
    save(s.catalog_database.insert().values(id="db", name="station", dialect="sqlite"))
    save(s.catalog_schema.insert().values(id="s", name="main", database_id="db"))
    save(s.catalog_table.insert().values(id="p", name="point", schema_id="s"))
    save(
        s.catalog_column.insert().values(
            id="c", name="code", table_id="p", data_type="text"
        )
    )


def _describe(author: Any, packet: dict) -> dict:
    author.usage["drafts"] += 1
    return {
        slot: dict(
            text="A unit of observation." if slot == "T" else "Observation code.",
            refs=[slot],
            issue="",
            basis="inferred",
            status="reviewed",
        )
        for slot in packet["slots"]
    }


def test_opt_in_checkpoint_and_guarded_readback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "station.sqlite"
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    config = settings(directory, "sqlite://" + str(source))
    with (
        open_storage(directory),
        closing(_jobs.Coordinator(config)) as jobs,
        TestClient(create_app(settings=config)) as c,
    ):
        _seed(source)
        jobs.load()
        c.app.state.coordinator = jobs
        accounts.bootstrap(OWNER, PASSWORD)
        assert c.get(API).status_code == 401
        login(c)
        viewer = invite_viewer(c)
        job = jobs.jobs["station"]
        job.stage = "complete"
        assert not c.get(API).json()["sources"][0]["enabled"]
        body = dict(database_name="station", enabled=True, include_examples=True)
        assert c.post(API + "/refresh", json=body).status_code == 202
        assert job.stage == "documentation"
        setting = policy.read("station", job.identity)
        assert setting.include_examples
        generate = Mock(side_effect=_describe)
        monkeypatch.setattr(pipeline.review, "describe", generate)
        with closing(job.source.open()) as db:
            pipeline.generate(db, setting)
            pipeline.generate(db, setting)
        assert generate.call_count == 1
        job.stage = "complete"
        query = API + "/dictionary?database_name=station"
        response = c.get(query)
        assert response.status_code == 200, response.text
        assert "observation-one" not in response.text
        report = response.json()
        assert report["run"]["status"] == "complete"
        assert len(report["items"]) == 2
        entry = report["items"][0]
        decision = dict(
            database_name="station",
            target_id=entry["target_id"],
            version=entry["version"],
            action="approve",
            reason="private owner note",
        )
        assert c.post(API + "/decision", json=decision).status_code == 200
        assert job.stage == "indexing"
        job.stage = "complete"
        assert c.post(API + "/decision", json=decision).status_code == 409
        login(c, viewer)
        assert c.post(API + "/decision", json=decision).status_code == 403
        assert c.post(API + "/refresh", json=body).status_code == 403
        assert c.get(API + "/preflight?database_name=station").status_code == 403
        public = c.get(query)
        assert len(public.json()["items"]) == 1 and public.json()["run"] is None
        assert (
            "private owner note" not in public.text
            and not public.json()["items"][0]["evidence"]
        )
        store().query_write(
            s.zone.insert().values(id="hidden", name="private", enabled=True)
        )
        assert c.get(query).status_code == 404


def test_partial_work_can_resume_without_reingesting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "station.sqlite"
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    config = settings(directory, "sqlite://" + str(source))
    with open_storage(directory), closing(_jobs.Coordinator(config)) as jobs:
        _seed(source)
        jobs.load()
        opt = policy.Policy(True, False, "version")
        with closing(jobs.jobs["station"].source.open()) as db:
            pipeline.generate(db, policy.Policy())
            assert dal.read("station")["run"] is None
            monkeypatch.setattr(
                pipeline.review, "describe", Mock(side_effect=RuntimeError("secret"))
            )
            pipeline.generate(db, opt)
            report = dal.read("station")["run"]
            assert report["status"] == "partial" and "secret" not in str(report)
            monkeypatch.setattr(pipeline.review, "describe", _describe)
            pipeline.generate(db, opt)
            done = dal.read("station")["run"]
            assert done["id"] == report["id"] and done["status"] == "complete"
            jobs.jobs["station"].stage = "documentation"
            jobs.document("station", enabled=False, include_examples=False)
            assert jobs.jobs["station"].stage == "indexing"


def test_ambiguous_candidates_preserve_only_complete_matches_for_author() -> None:
    matches = [
        dict(matched=2, compared=2, coverage_complete=True),
        dict(matched=1, compared=1, coverage_complete=False),
    ]
    packet = {
        "slots": {},
        "evidence": {
            "R0": dict(status="ambiguous", alternatives=matches),
            "R1": dict(status="contradicted"),
        },
    }
    projected = pipeline._model_packet(packet)["evidence"]
    assert list(projected) == ["R0"]
    assert projected["R0"]["alternatives"] == matches[:1]
    assert len(packet["evidence"]["R0"]["alternatives"]) == 2
