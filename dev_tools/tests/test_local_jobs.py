# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""No warehouse or provider connections are made in these scheduler tests."""

from contextlib import closing
import json
from pathlib import Path
from time import time
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from dev_tools.tests.test_local_web import OWNER, PASSWORD, invite_viewer, login
from py_ontology import _jobs, _runtime, ModelEndpoint
from py_ontology._jobs import Coordinator, Job
from py_ontology._server import create_app
from py_ontology._sources import Source
from py_ontology._storage import open_storage
from py_ontology.config import load_settings
from py_ontology.web import accounts, models

BASE = "/api/semantic-compilation"
ENDPOINT = ModelEndpoint("https://example.org/v1", "test", "private-key")


def settings(path: Path, *sources: str):
    return load_settings(
        data_dir=path,
        environ={},
        reasoning=ENDPOINT,
        embedding=ENDPOINT,
        sources=list(sources),
    )


def test_private_failures_and_admin_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = settings(
        tmp_path, "sqlite:///demo.sqlite", "unsupported://secret:password@db/no"
    )
    with (
        open_storage(tmp_path),
        closing(Coordinator(config)) as jobs,
        TestClient(create_app(settings=config)) as client,
    ):
        accounts.bootstrap(OWNER, PASSWORD)
        login(client)
        jobs.load()
        client.app.state.coordinator = jobs
        probe = Mock(side_effect=RuntimeError("sensitive provider response"))
        monkeypatch.setattr(models, "_probe", probe)
        jobs._advance()
        assert "reasoning probe failed" in jobs.readiness()["error"]
        recovery = BASE + "/retry?database_name=demo"
        assert client.post(recovery).status_code == 202
        probe.side_effect = None
        probe.return_value = models.Probe(dimensions=3)
        assert jobs._validate() and jobs._validate()
        assert [c.args[0] for c in probe.call_args_list] == [
            "reasoning",
            "reasoning",
            "embedding",
        ]
        assert client.post(BASE + "/reindex?database_name=missing").status_code == 404
        assert client.post(BASE + "/reindex").status_code == 409
        jobs.jobs["demo"].error = "ingestion timed out"
        login(client, invite_viewer(client))
        status = client.get(BASE + "/status").json()
        assert status["sources"] == {
            "demo": "ingestion timed out",
            "Source 2": "configuration failed",
        }
        assert client.post(recovery).status_code == 403
        assert client.post(BASE + "/reindex").status_code == 403
        assert not client.get("/api/health").json()["queryable"]
        for secret in ("private-key", "sensitive", "password", "example.org"):
            assert secret not in str(status)
    assert not _runtime.current().reasoning


def test_repair_never_skips_a_pending_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = settings(tmp_path, "sqlite:///demo.sqlite")
    with open_storage(tmp_path), closing(Coordinator(config)) as jobs:
        jobs.load()
        job = jobs.jobs["demo"]
        job.stage = "compilation"
        job.error = "reindex required"
        monkeypatch.setattr(_jobs.reindex, "sources", lambda: {"demo"})
        jobs.enqueue("demo", rebuild=True)
        jobs.load()
        job = jobs.jobs["demo"]
        assert job.stage == "indexing"
        job.process = Mock()
        job.pipe = Mock()
        job.pipe.recv.return_value = "complete"
        job.poll()
        assert job.process is None
        jobs.load()
        assert jobs.jobs["demo"].stage == "compilation"
        assert jobs.jobs["demo"].completed == 0


def test_job_timeout_terminates_blocked_driver(monkeypatch: pytest.MonkeyPatch):
    process = Mock()
    pipe = Mock()
    pipe.poll.return_value = False
    job = Job(
        Source.startup("sqlite:///music.sqlite"), "identity", process=process, pipe=pipe
    )
    monkeypatch.setattr(_jobs, "monotonic", lambda: 901)
    job.poll()
    assert job.error == "ingestion timed out"
    process.terminate.assert_called_once()
    process.kill.assert_called_once()
    pipe.close.assert_called_once()
    assert job.process is None


def test_duplicate_sources_cannot_claim_one_catalog(tmp_path: Path):
    config = settings(
        tmp_path, "sqlite:///db.sqlite", "duckdb:///DB.duckdb", "sqlite:///music.sqlite"
    )
    with open_storage(tmp_path), closing(Coordinator(config)) as jobs:
        jobs.load()
        assert jobs.invalid == dict(
            db="duplicate source name", DB="duplicate source name"
        )
        assert list(jobs.jobs) == ["music"]
        assert _runtime.source_for("music") and not _runtime.source_for("db")


def test_chat_stays_available_while_another_source_warms(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    config = settings(tmp_path, "sqlite:///music.sqlite", "sqlite:///sales.sqlite")
    with open_storage(tmp_path), closing(Coordinator(config)) as jobs:
        jobs.load()
        jobs._validated = jobs.models
        music, sales = jobs.jobs.values()
        music.stage = sales.stage = "complete"
        current, replacement = Mock(failed=False), Mock(failed=False)
        current.spec.sources = (music.source,)
        current.available = {"music"}
        replacement.spec.sources = (music.source, sales.source)
        replacement.available = set()
        jobs.pool = current
        monkeypatch.setattr(_jobs, "ChatPool", Mock(return_value=replacement))
        jobs._refresh_chat(replacement.spec.sources)
        assert jobs.chat("music") is current
        assert jobs.status()["sources"]["sales"] == "starting chat"
        current.shutdown.assert_not_called()
        replacement.available = {"music", "sales"}
        jobs._refresh_chat(replacement.spec.sources)
        current.shutdown.assert_called_once_with(drain=True)
        assert jobs.chat("sales") is replacement


def test_reviewer_save_refreshes_only_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = settings(tmp_path, "sqlite:///music.sqlite", "sqlite:///sales.sqlite")
    with (
        open_storage(tmp_path),
        closing(Coordinator(config)) as jobs,
        TestClient(create_app(settings=config)) as client,
    ):
        accounts.bootstrap(OWNER, PASSWORD)
        login(client)
        jobs.load()
        jobs._validated = jobs.models
        client.app.state.coordinator = jobs
        music, sales = jobs.jobs.values()
        music.stage = "complete"
        music.completed = time()
        music.checkpoint()
        identities = [j.identity for j in jobs.jobs.values()]
        sales.process = worker = Mock()
        jobs.pool = previous = Mock()
        previous.spec.sources = (music.source,)
        jobs._next_pool = warming = Mock()
        warming.spec.sources = (music.source, sales.source)
        probe = Mock(return_value=models.Probe())
        monkeypatch.setattr(models, "_probe", probe)
        pool = Mock(return_value=Mock(available={"music"}))
        monkeypatch.setattr(_jobs, "ChatPool", pool)
        body = dict(
            role="reviewer", revision=0, endpoint="https://judge.example", model="judge"
        )
        path = "/api/configurations/models"
        assert client.put(path, json=body).status_code == 200
        previous.shutdown.assert_called_once_with(drain=True)
        warming.shutdown.assert_called_once_with()
        assert jobs.pool is None
        assert jobs.models == _runtime.current() == jobs._validated
        jobs._advance()
        assert pool.call_args.args[0].models.reviewer == ModelEndpoint(
            body["endpoint"], "judge"
        )
        assert jobs.jobs["sales"] is sales and sales.process is worker
        assert jobs.jobs["music"] is music and music.stage == "complete"
        worker.terminate.assert_not_called()
        probe.assert_called_once_with("reviewer", jobs.models.reviewer)
        assert client.put(path, json=body).status_code == 409
        assert jobs.pool is pool.return_value
        pool.return_value.spec.sources = (music.source,)
        assert (
            client.put(path, json=dict(body, revision=1, enabled=False)).status_code
            == 200
        )
        assert jobs.models.reviewer is None and not _runtime.current().reviewer
        worker.terminate.assert_not_called()
        sales.process = None
        jobs.load()
        assert [j.identity for j in jobs.jobs.values()] == identities
        assert jobs.jobs["music"].stage == "complete"


def test_failed_reviewer_probe_blocks_chat_but_preserves_ingestion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = load_settings(
        data_dir=tmp_path,
        environ={},
        reasoning=ENDPOINT,
        embedding=ENDPOINT,
        reviewer=ModelEndpoint("https://judge.example", "review", "secret"),
        sources=["sqlite:///music.sqlite", "sqlite:///sales.sqlite"],
    )
    with open_storage(tmp_path), closing(Coordinator(config)) as jobs:
        jobs.load()
        music, sales = jobs.jobs.values()
        music.stage, music.completed = "complete", time()
        launch, pool = Mock(), Mock(return_value=Mock(available={"music"}))
        monkeypatch.setattr(sales, "launch", launch)
        monkeypatch.setattr(_jobs, "ChatPool", pool)
        monkeypatch.setattr(jobs, "_check_index", Mock())
        result = models.Probe(dimensions=3)
        probe = Mock(side_effect=[result, result, RuntimeError("sensitive")])
        monkeypatch.setattr(models, "_probe", probe)
        jobs._advance()
        assert jobs.status()["sources"]["music"] == "reviewer probe failed"
        assert not jobs.status()["queryable"]
        assert "sensitive" not in str(jobs.status())
        pool.assert_not_called()
        assert launch.call_args.args[0].models.reviewer is None
        assert probe.call_args.args[0] == "reviewer"
        jobs.enqueue("music", rebuild=False)
        probe.side_effect = None
        probe.return_value = result
        jobs._advance()
        assert music.stage == "complete"
        assert pool.call_args.args[0].models.reviewer == config.reviewer


def test_metadata_and_chart_clients_use_current_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from auto_ontology.retrieval.entity_coverage import main
    from auto_ontology.retrieval.text_to_sql.visualization import analyze
    from auto_ontology.retrieval.text_to_sql.visualization.prompts import (
        VisualizationDecisionModel,
    )
    from auto_ontology.server.metadata import service
    from auto_ontology.server.chat import router

    monkeypatch.setattr(service, "get_data_objects_retriever", Mock())
    monkeypatch.setattr(service, "get_semantic_objects_retriever", Mock())
    monkeypatch.setattr(main, "fetch_custom_analyses", lambda: [])
    run = Mock(return_value={"path_state": {"final_response": {"coverage": 1}}})
    monkeypatch.setattr(main, "run", run)
    decide = Mock(
        return_value=VisualizationDecisionModel(
            render_as="table", table_title='  "Track totals."  '
        )
    )
    monkeypatch.setattr(analyze, "invoke_with_structured_output", decide)
    monkeypatch.setattr(router, "is_flag_enabled", lambda key: True)
    save = Mock()
    monkeypatch.setattr(router, "persist_result_message", save)
    slot = Mock(question="Tracks?")
    slot.cancelled.is_set.return_value = False
    with open_storage(tmp_path), closing(Coordinator(settings(tmp_path))) as jobs:
        jobs.load()
        for model in ("first", "second"):
            endpoint = ModelEndpoint(ENDPOINT.endpoint, model)
            _runtime.install(
                _runtime.Models(reasoning=endpoint, non_reasoning=endpoint)
            )
            _runtime.publish_ready({"music"})
            assert service.entity_coverage("Tracks?") == {"coverage": 1}
            state = run.call_args.args[0]
            assert state["llm"].model_name == model
            assert state["path_state"]["target_db"] == "music"
            rows = ['[{"tracks":3503}]']
            event = router._build_charts_event(
                slot, {"response": "Tracks", "sql_response_from_db": rows}
            )
            assert decide.call_args.args[0].model_name == model
            assert event == {
                "type": "charts",
                "content": "Track totals",
                "sql_response": json.dumps(rows),
            }
            assert save.call_args.kwargs["content"] == event["content"]
            assert save.call_args.kwargs["sql_response"] == event["sql_response"]
    assert decide.call_count == save.call_count == 2


def test_automatic_pass_follows_index_and_keeps_chat_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = settings(tmp_path, "sqlite:///station.sqlite")
    with open_storage(tmp_path), closing(Coordinator(config)) as jobs:
        jobs.load()
        job = jobs.jobs["station"]
        jobs._validated = jobs.models
        monkeypatch.setattr(jobs, "_check_index", Mock())
        monkeypatch.setattr(Job, "launch", Mock())
        job.stage = "compilation"
        job.pipe = Mock()
        job.process = Mock()
        job.pipe.recv.side_effect = ["indexing", "complete"]
        jobs.pool = Mock(failed=False)
        jobs.pool.spec.sources = (job.source,)
        jobs.pool.available = {"station"}
        jobs._advance()
        assert job.stage == "documentation"
        assert jobs.status()["compilation"] == "compiled"
        assert jobs.chat("station") is jobs.pool
        assert jobs.dictionary_sources()[0]["state"] == "documentation"
        job.pipe = Mock()
        job.process = Mock()
        job.pipe.recv.return_value = "failed"
        jobs._advance()
        assert job.stage == "complete" and not job.error
        assert (
            jobs.dictionary_sources()[0]["documentation_error"]
            == "documentation failed"
        )
        pool = jobs.pool
        jobs.document("station", enabled=True, include_examples=False)
        assert jobs.chat("station") is pool
        jobs.document("station", enabled=False, include_examples=False)
        assert jobs.chat("station") is pool
        pool.shutdown.assert_not_called()


def test_restart_keeps_opt_out_and_revokes_examples_on_model_change(tmp_path: Path):
    from dataclasses import replace
    from py_ontology.documentation import policy

    config = replace(
        settings(tmp_path, "sqlite:///station.sqlite"), documentation_examples=True
    )
    with open_storage(tmp_path):
        with closing(Coordinator(config)) as jobs:
            jobs.load()
            job = jobs.jobs["station"]
            setting = policy.read("station", job.identity)
            assert setting.enabled and setting.include_examples
            job.checkpoint()
            jobs.load()
            assert policy.read("station", job.identity) == setting
        other = replace(
            config, reasoning=ModelEndpoint("https://example.com/v1", "new")
        )
        with closing(Coordinator(other)) as jobs:
            jobs.load()
            assert not jobs.dictionary_sources()[0]["include_examples"]
        with closing(Coordinator(config)) as jobs:
            jobs.load()
            assert not jobs.dictionary_sources()[0]["include_examples"]
            job = jobs.jobs["station"]
            job.process = Mock()
            jobs.document("station", enabled=False, include_examples=False)
            job.process.terminate.assert_not_called()
            job.process = None
            jobs.load()
            assert not jobs.dictionary_sources()[0]["enabled"]


def test_web_registration_is_once_and_consent_dies_on_removal(tmp_path: Path):
    import sqlite3

    config = load_settings(
        data_dir=tmp_path / "instance",
        environ={},
        reasoning=ENDPOINT,
        embedding=ENDPOINT,
    )
    config.data_dir.mkdir(mode=0o700)
    source = tmp_path / "demo.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE metric(v)")
    data = dict(connection=dict(database="demo", type="sqlite", path=str(source)))
    url = "/api/connections"
    with (
        open_storage(config.data_dir),
        closing(Coordinator(config)) as jobs,
        TestClient(create_app(settings=config)) as client,
    ):
        accounts.bootstrap(OWNER, PASSWORD)
        login(client)
        jobs.load()
        client.app.state.coordinator = jobs
        assert client.post(url + "/test", json=data).is_success
        assert not jobs.jobs
        assert client.post(url, json=dict(data, documentation_examples=True)).is_success
        assert jobs.dictionary_sources()[0]["include_examples"]
        assert client.delete(url + "/demo").is_success
        assert not jobs.jobs
        assert client.post(url, json=data).is_success
        result = jobs.dictionary_sources()[0]
        assert result["enabled"] and not result["include_examples"]
