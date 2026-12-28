# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Only temporary source files and connector doubles are used."""

from contextlib import closing
from unittest.mock import patch
import pandas as pd
from pathlib import Path
import sqlite3

import duckdb
from fastapi.testclient import TestClient
import pytest

from auto_ontology.connectors import registry
from dev_tools.tests.test_local_web import OWNER, PASSWORD, login, invite_viewer
from py_ontology import _secrets
from py_ontology._storage import open_storage
from py_ontology._sources import Source
from py_ontology._server import create_app
from py_ontology.web.accounts import bootstrap

URL = "/api/connections"


@pytest.mark.parametrize("kind", ["sqlite", "duckdb"])
def test_files(tmp_path: Path, kind: str):
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    source = tmp_path / ("demo #1 %2F." + kind)
    with closing((sqlite3 if kind == "sqlite" else duckdb).connect(str(source))) as db:
        db.execute("CREATE TABLE artist (id int)")
    before = source.read_bytes()
    with open_storage(directory), TestClient(create_app()) as client:
        bootstrap(OWNER, PASSWORD)
        login(client)
        link = tmp_path / "link"
        link.hardlink_to(source)
        for invalid in (link, directory / "ontology.sqlite3", tmp_path / "missing"):
            data = dict(database="demo", type=kind, path=str(invalid))
            assert (
                client.post(URL + "/test", json={"connection": data}).status_code == 422
            )
        link.unlink()
        data.update(path=str(source), table_allow_regex="artist")
        result = client.post(URL + "/test", json={"connection": data})
        assert result.status_code == 200, result.text
        assert "main" in result.json()["schemas"]
        assert not client.get(URL).json()["count"]
        assert client.post(URL, json={"connection": data}).status_code == 201
        assert _secrets.read("source:demo")[1]["path"] == str(source.resolve())
        assert (
            client.get("/api/semantic-compilation/status").json()["sources"]["demo"]
            == "pending ingestion"
        )
        duplicate = dict(data, database="DEMO")
        assert client.post(URL, json={"connection": duplicate}).status_code == 409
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

    create = registry.create_connector
    monkeypatch.setattr(registry, "create_connector", connect)
    common = {"host": "db.example.org", "user": "alice", "password": "sensitive"}
    inputs = {
        "postgres": common,
        "postgresql": dict(common, schemas=["public"], table_allow_regex="^artists$"),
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
    # Generic ODBC has no standalone connection form or saved credential policy.
    assert set(inputs) == registry.CONNECTOR_REGISTRY.keys() - {
        "sqlite",
        "duckdb",
        "odbc",
    }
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
            # Use the real URL parser and registry for worker dispatch. Only
            # replace the driver boundary, never contact the supplied host.
            spec = Source.saved(_secrets.read("source:" + kind)[1])
            assert Source.startup(spec.url).name == kind
            assert "sensitive" not in repr(spec)
            driver = registry.CONNECTOR_REGISTRY[kind]
            with (
                patch.object(registry, "create_connector", create),
                patch.object(driver, "__init__", return_value=None) as init,
                patch.object(driver, "database_name", kind),
                patch.object(
                    driver,
                    "get_tables",
                    return_value=pd.DataFrame(
                        [{"table_schema": "public", "table_name": "artists"}]
                    ),
                ),
                patch.object(
                    driver, "execute", return_value=pd.DataFrame([{"artists": 3}])
                ) as execute,
                patch.object(driver, "close"),
                closing(spec.open()) as worker,
            ):
                assert type(worker) is driver
                if kind == "postgresql":
                    init.assert_called_once_with(spec.url, schemas=["public"])
                    assert worker.table_filter.keep("artists")
                    assert not worker.table_filter.keep("other")
                assert worker.get_tables()["table_name"].tolist() == ["artists"]
                query = "SELECT COUNT(*) AS artists FROM artists"
                assert worker.execute(query)["artists"].tolist() == [3]
                execute.assert_called_once_with(query)
        assert (
            registry.CONNECTOR_REGISTRY["postgres"]
            is registry.CONNECTOR_REGISTRY["postgresql"]
        )
        assert "sensitive" not in client.get(URL).text
        update = dict(common, type="postgresql", database="postgresql", password="")
        for invalid in ("public", [""], ["PUBLIC"], ["missing"]):
            result = client.put(
                URL + "/postgresql", json={"connection": dict(update, schemas=invalid)}
            )
            assert result.status_code == 422
        assert _secrets.read("source:postgresql")[1]["schemas"] == ["public"]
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
