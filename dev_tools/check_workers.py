# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the installed package with real Chinook SQL and a local model fixture."""

from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Any
from uuid import uuid4

import httpx
from py_ontology import ModelEndpoint, OntologyService

OWNER = "owner@example.org"
PASSWORD = "local test passphrase"
STATUS = "/api/semantic-compilation/status"
TOGGLE = "/api/configurations/semantic-compilation"
TRACKS = "SELECT COUNT(*) AS tracks FROM Track"
TOTAL = "SELECT ROUND(SUM(Total), 2) AS total FROM Invoice"


def example(schema: dict, root: dict) -> Any:
    """Minimal structured responses, including nested Pydantic definitions."""
    if "$ref" in schema:
        return example(root["$defs"][schema["$ref"].split("/")[-1]], root)
    if "enum" in schema:
        return schema["enum"][0]
    if "anyOf" in schema:
        return example(schema["anyOf"][0], root)
    if "properties" in schema:
        return {
            key: example(value, root) for key, value in schema["properties"].items()
        }
    return dict(array=[], string="sample", number=0.5, integer=1, boolean=False).get(
        schema.get("type")
    )


def call(name: str, **arguments: Any) -> dict:
    function = dict(name=name, arguments=json.dumps(arguments))
    return dict(
        role="assistant",
        content=None,
        tool_calls=[dict(id="call_" + name, type="function", function=function)],
    )


def respond(data: dict) -> dict:
    messages = data["messages"]
    prompt = messages[-1]["content"]
    shape = data.get("response_format", {}).get("json_schema", {})
    name = shape.get("name")
    schema = shape.get("schema", {})
    tools = {tool["function"]["name"] for tool in data.get("tools", [])}
    if "check" in tools:
        return call("check", ok=True)
    invoices = any(
        "invoice total" in str(m["content"]).lower()
        for m in messages
        if m["role"] == "user"
    )
    if "retrieve" in tools and not any(m["role"] == "tool" for m in messages):
        return call("retrieve", query="Invoice" if invoices else "Track")
    if "submit" in tools:
        if invoices:
            return call("submit", sql=TOTAL, response="The invoice total is 2328.60.")
        return call("submit", sql=TRACKS, response="There are 3503 tracks.")
    if name == "RawTableTermsResult":
        payload = {
            "terms": [
                {
                    "name": prompt.splitlines()[0].split(": ")[-1],
                    "description": "Music record",
                    "attributes": [
                        dict(source_column=c, display_name=c)
                        for c in re.findall(r"source_column=(\w+)", prompt)
                    ],
                }
            ]
        }
    elif name == "VisualizationRecommendation":
        field = "total" if invoices else "tracks"
        payload = {
            "plots": [
                dict(
                    plot_type="kpi",
                    title=field.title(),
                    x=None,
                    y=field,
                    hue=None,
                    y_format="number",
                )
            ]
        }
    elif name == "check":
        payload = {"ok": True}
    else:
        payload = example(schema, schema)
    return dict(role="assistant", content=json.dumps(payload) if shape else "Chinook")


class Provider(BaseHTTPRequestHandler):
    unexpected: list[str] = []

    def log_message(self, *args: Any) -> None:
        pass

    def do_POST(self) -> None:
        if "authorization" in self.headers or self.path not in {
            "/v1/embeddings",
            "/v1/chat/completions",
        }:
            self.unexpected.append(self.path)
            self.send_error(400)
            return
        data = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if "input" in data:
            answer = dict(
                data=[
                    dict(index=i, embedding=[1, 0.1, 0.4], object="embedding")
                    for i in range(len(data["input"]))
                ],
                model="test",
                object="list",
            )
        else:
            answer = dict(
                id="chatcmpl-1",
                model="test",
                created=12345,
                object="chat.completion",
                choices=[dict(index=0, message=respond(data), finish_reason="stop")],
            )
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())


def login(service: OntologyService) -> httpx.Client:
    client = httpx.Client(base_url=service.url, timeout=90, trust_env=False)
    response = client.post(
        "/api/auth/sign-in/email", json=dict(email=OWNER, password=PASSWORD)
    )
    client.headers["X-CSRF-Token"] = response.raise_for_status().json()["csrf_token"]
    return client


def ask(client: httpx.Client, question: str, sql: str, expected: dict) -> str:
    conversation = str(uuid4())
    result = client.post(
        "/api/chat/completions",
        json=dict(
            question=question,
            conversation_id=conversation,
            target_db="music",
            prediction=False,
        ),
    )
    lines = result.raise_for_status().text.strip().splitlines()
    assert lines[-1] == "data: [DONE]", lines[-1:]
    events = [json.loads(line[6:]) for line in lines[:-1] if line.startswith("data: ")]
    answers = [e["answer"] for e in events if e["type"] == "result"]
    assert len(answers) == 1, events[-2:]
    answer = answers[0]
    assert answer["sql_code"] == sql, answer
    assert json.loads(answer["sql_response_from_db"][0]) == [expected]
    charts = [e["content"] for e in events if e["type"] == "charts"]
    assert len(charts) == 1 and "kpi" in charts[0], charts
    return "/api/conversations/" + conversation


def blocked(service: OntologyService, reason: str) -> None:
    try:
        service.wait_until_queryable(timeout=90)
    except RuntimeError as exc:
        assert reason in str(exc), str(exc)
    else:
        raise AssertionError("Unexpectedly queryable")


def verify(directory: Path, model: ModelEndpoint) -> None:
    home = directory / "instance"
    path = directory / "music.sqlite"
    sql = Path(__file__).parent / "fixtures/sql/chinook.sql"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(sql.read_text(encoding="utf-8-sig"))
        db.commit()
    before = path.read_bytes()
    with (
        OntologyService(
            data_dir=home, port=0, admin_email=OWNER, admin_password=PASSWORD
        ) as service,
        closing(login(service)) as client,
    ):
        blocked(service, "Missing")
        client.put(TOGGLE, json={"enabled": False}).raise_for_status()
        source = {"database": "music", "type": "sqlite", "path": str(path)}
        client.post("/api/connections", json={"connection": source}).raise_for_status()
        assert not client.get(STATUS).json()["queryable"]

    # A saved source must run automatically at upgrade, respecting a saved pause.
    with (
        OntologyService(
            data_dir=home, port=0, reasoning=model, embedding=model
        ) as service,
        closing(login(service)) as client,
    ):
        blocked(service, "music: paused")
        with closing(sqlite3.connect(home / "ontology.sqlite3")) as db:
            assert db.execute("SELECT COUNT(*) FROM catalog_table").fetchone() == (11,)
        client.put(TOGGLE, json={"enabled": True}).raise_for_status()
        service.wait_until_queryable(timeout=90)
        assert client.get("/api/health").json()["queryable"]
        transcript = ask(client, "How many tracks are there?", TRACKS, {"tracks": 3503})
        client.post(
            "/api/semantic-compilation/reindex?database_name=music"
        ).raise_for_status()
        service.wait_until_queryable(timeout=90)
        ask(client, "What is the invoice total?", TOTAL, {"total": 2328.6})

    with (
        OntologyService(
            data_dir=home, port=0, reasoning=model, embedding=model
        ) as service,
        closing(login(service)) as client,
    ):
        service.wait_until_queryable(timeout=90)
        history = client.get(transcript).raise_for_status()
        assert TRACKS in history.text and "3503" in history.text
    # Fully managed setup needs no previous browser saves. A bad source
    # must not take a working source out of service, even during retry.
    unavailable = directory / "missing.sqlite"
    with (
        OntologyService(
            data_dir=directory / "managed",
            port=0,
            admin_email=OWNER,
            admin_password=PASSWORD,
            reasoning=model,
            embedding=model,
            sources=["sqlite://" + str(p) for p in (unavailable, path)],
        ) as service,
        closing(login(service)) as client,
    ):
        try:
            service.wait_until_queryable(timeout=0)
        except TimeoutError as error:
            assert "music" in str(error) or "source status update" in str(error)
        else:
            raise AssertionError("A fresh catalog was unexpectedly ready")
        service.wait_until_queryable(timeout=90)
        assert client.get(STATUS).json()["sources"] == {
            "missing": "ingestion failed",
            "music": "ready",
        }
        client.post(
            "/api/semantic-compilation/retry?database_name=missing"
        ).raise_for_status()
        assert client.get("/api/health").json()["queryable"]
        ask(client, "How many tracks are there?", TRACKS, {"tracks": 3503})
    assert not unavailable.exists()
    assert before == path.read_bytes()
    assert not Provider.unexpected


if __name__ == "__main__":
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server,
        TemporaryDirectory() as temp,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            verify(
                Path(temp),
                ModelEndpoint(f"http://127.0.0.1:{server.server_port}/v1", "test"),
            )
        finally:
            server.shutdown()
