# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Only temporary source files and connector doubles are used."""

from contextlib import closing
from pathlib import Path
import sqlite3

import duckdb
from fastapi.testclient import TestClient
import pytest

from auto_ontology.connectors import registry
from dev_tools.tests.test_local_web import OWNER, PASSWORD, login, invite_viewer
from py_ontology import _secrets
from py_ontology._storage import open_storage
from py_ontology._server import create_app
from py_ontology.web.accounts import bootstrap

URL = "/api/connections"


@pytest.mark.parametrize("kind", ["sqlite", "duckdb"])
def test_files(tmp_path: Path, kind: str):
    directory = tmp_path / "private"
    directory.mkdir()
    source = tmp_path / ("demo." + kind)
    with closing((sqlite3 if kind == "sqlite" else duckdb).connect(str(source))) as db:
        db.execute("CREATE TABLE artist (id int)")
    before = source.read_bytes()
    with open_storage(directory), TestClient(create_app()) as client:
        bootstrap(OWNER, PASSWORD)
        login(client)
        link = tmp_path / "link"
        link.symlink_to(directory / "ontology.sqlite3")
        for invalid in (link, directory / "ontology.sqlite3", tmp_path / "missing"):
            data = dict(database="demo", type=kind, path=str(invalid))
            assert (
                client.post(URL + "/test", json={"connection": data}).status_code == 422
            )
        data.update(path=str(source), table_allow_regex="artist")
        result = client.post(URL + "/test", json={"connection": data})
        assert result.status_code == 200, result.text
        assert "main" in result.json()["schemas"]
        assert not client.get(URL).json()["count"]
        assert client.post(URL, json={"connection": data}).status_code == 201
        assert (
            client.get("/api/semantic-compilation/status").json()["sources"]["demo"]
            == "pending ingestion"
        )
        data["table_allow_regex"] = "["
        assert client.put(URL + "/demo", json={"connection": data}).status_code == 422
        assert _secrets.read("source:demo")[1]["table_allow_regex"] == "artist"
        login(client, invite_viewer(client))
        assert str(source) not in client.get(URL).text
        assert source.read_bytes() == before


def test_remote(tmp_path: Path, monkeypatch):
    opened = []

    class Connector:
        def get_schemas(self):
            return ["public"]

        def close(self):
            pass

    def connect(url):
        opened.append(url)
        return Connector()

    monkeypatch.setattr(registry, "create_connector", connect)
    common = {"host": "db.example.org", "user": "alice", "password": "sensitive"}
    inputs = {
        "postgres": common,
        "postgresql": common,
        "mysql": common,
        "oracle": common,
        "clickhouse": common,
        "trino": common,
        "heavydb": common,
        "kyuubi": common,
        "fabric": dict(
            common, host="example.datawarehouse.fabric.microsoft.com", token_auth=False
        ),
        "databricks": dict(
            host="db.example.org", password="sensitive", http_path="/warehouse"
        ),
        "snowflake": dict(
            user="alice", account="acme", password="sensitive", warehouse="wh"
        ),
        "bigquery": dict(project="demo", datasets=["demo.data"], auth_mode="adc"),
    }
    assert set(inputs) == registry.CONNECTOR_REGISTRY.keys() - {"sqlite", "duckdb"}
    with open_storage(tmp_path), TestClient(create_app()) as client:
        bootstrap(OWNER, PASSWORD)
        login(client)
        for kind, options in inputs.items():
            fields = dict(options, database=kind, type=kind)
            tested = client.post(URL + "/test", json={"connection": fields})
            assert tested.status_code == 200, (kind, tested.text)
            assert tested.json()["schemas"] == ["public"]
            saved = client.post(URL, json={"connection": fields})
            assert saved.status_code == 201, (kind, saved.text)
            assert "sensitive" not in saved.text
        assert "sensitive" not in client.get(URL).text
        update = dict(common, type="postgresql", database="postgresql", password="")
        assert (
            client.put(URL + "/postgresql", json={"connection": update}).status_code
            == 200
        )
        assert "sensitive" in opened[-1]
        update["host"] = "other.example.org"
        assert (
            client.put(URL + "/postgresql", json={"connection": update}).status_code
            == 422
        )
        assert client.delete(URL + "/postgresql").status_code == 200
        assert _secrets.read("source:postgresql") == (0, {})
    assert b"sensitive" not in (tmp_path / "ontology.sqlite3").read_bytes()
