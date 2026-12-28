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
from threading import Event, Thread
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import httpx
import yaml
from auto_ontology.connectors.local_files import source_url
from py_ontology import ModelEndpoint, OntologyService

OWNER = "owner@example.org"
PASSWORD = "local test passphrase"
STATUS = "/api/semantic-compilation/status"
TOGGLE = "/api/configurations/semantic-compilation"
ARTIST = (
    "SELECT a.Name AS artist, COUNT(t.TrackId) AS tracks FROM main.Artist a "
    "JOIN main.Album al ON al.ArtistId = a.ArtistId JOIN main.Track t ON t.AlbumId = al.AlbumId "
    "GROUP BY a.ArtistId, a.Name ORDER BY tracks DESC, a.Name LIMIT 1"
)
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
        tool_calls=[dict(id="call_" + uuid4().hex, type="function", function=function)],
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
    artist = any(
        "most tracks" in str(m["content"]).lower()
        for m in messages
        if m["role"] == "user"
    )
    tables = (
        ["Track", "Album", "Artist"] if artist else ["Invoice" if invoices else "Track"]
    )
    turn = sum(m["role"] == "tool" for m in messages)
    if "retrieve" in tools and turn < len(tables):
        return call("retrieve", query=tables[turn])
    if "submit" in tools:
        if artist:
            return call("submit", sql=ARTIST, response="Iron Maiden has 213 tracks.")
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
    elif name == "QuestionExtractionLiteModel":
        payload = {
            "sanitized_question": "How many tracks are there?",
            "required_entity_name": ["Track"],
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
    elif name == "dictionary":
        # A successful review must not propose a replacement or raise an
        # issue. The generic string placeholder would contradict "accept".
        payload = example(schema, schema)
        if payload and all(isinstance(v, bool) for v in payload.values()):
            return dict(
                role="assistant", content=json.dumps(dict.fromkeys(payload, True))
            )
        for item in payload.values():
            if "decision" in item:
                item.update(decision="accept", text="", issue="", refs=[])
        if "T" in payload and "decision" not in payload["T"]:
            if role := json.loads(prompt).get("scope", {}).get("lookup_role"):
                payload["T"].update(text=role["text"], refs=[role["link"]])
    else:
        payload = example(schema, schema)
    return dict(role="assistant", content=json.dumps(payload) if shape else "Chinook")


class Provider(BaseHTTPRequestHandler):
    unexpected: list[str] = []
    pause = ""
    entered = Event()
    resume = Event()

    @classmethod
    def hold(cls, stage: str) -> None:
        cls.entered.clear()
        cls.resume.clear()
        cls.pause = stage

    @classmethod
    def release(cls) -> None:
        cls.pause = ""
        cls.resume.set()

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
        shape = data.get("response_format", {}).get("json_schema", {}).get("name")
        if (
            (self.pause == "documentation" and shape == "dictionary")
            or (self.pause == "compile" and shape == "RawTableTermsResult")
            or (
                self.pause == "chat"
                and any(
                    t["function"]["name"] == "retrieve" for t in data.get("tools", [])
                )
            )
        ):
            # Hold the real worker inside a model call until the owner
            # terminates it. Do not write back into a dead socket.
            self.entered.set()
            self.resume.wait(60)
            return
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
    assert all(str(value) in answer["response"] for value in expected.values())
    assert json.loads(answer["sql_response_from_db"][0]) == [expected]
    charts = [e["content"] for e in events if e["type"] == "charts"]
    assert len(charts) == 1 and "kpi" in charts[0], charts
    return "/api/conversations/" + conversation


def cancel(client: httpx.Client) -> None:
    conversation = str(uuid4())
    Provider.hold("chat")
    with ThreadPoolExecutor(1) as pool:
        try:
            pending = pool.submit(
                client.post,
                "/api/chat/completions",
                json=dict(
                    question="How many tracks are there?",
                    target_db="music",
                    prediction=False,
                    conversation_id=conversation,
                ),
            )
            assert Provider.entered.wait(45)
            response = client.post(
                "/api/chat/cancel", params={"conversation_id": conversation}
            )
            assert response.raise_for_status().json() == {"cancelled": True}
            stream = pending.result(timeout=20).raise_for_status().text
            assert "[DONE]" in stream and '"type": "result"' not in stream
        finally:
            Provider.release()


def blocked(service: OntologyService, reason: str) -> None:
    try:
        service.wait_until_queryable(timeout=90)
    except RuntimeError as exc:
        assert reason in str(exc), str(exc)
    else:
        raise AssertionError("Unexpectedly queryable")


def export(client: httpx.Client) -> dict:
    response = client.post("/api/model/export", json={}).raise_for_status()
    return yaml.safe_load(response.text)


def edit_model(client: httpx.Client) -> tuple[str, str]:
    document = export(client)
    layer = document["semantic_layer"]
    term = next(t for t in layer["terms"] if t["name"].casefold() == "track")
    term["description"] = "ReleaseFixture recording"
    edge = layer["semantic_fks"][0]
    edge["use_in_join_paths"] = False
    layer["sql_attributes"]["manual"].append(
        dict(
            id=str(uuid4()),
            name="ReleaseFixture duration",
            description="ReleaseFixture duration in seconds",
            term_id=term["id"],
            sql="SELECT Milliseconds / 1000.0 AS seconds FROM main.Track",
        )
    )
    response = client.post(
        "/api/model/import?replace=true&embed=true",
        content=yaml.safe_dump(document),
        headers={"content-type": "application/yaml"},
    )
    assert response.is_success, response.text[:300]
    return edge["column_attribute_id"], edge["column_id"]


def read_model(client: httpx.Client, home: Path, edge: tuple[str, str]) -> None:
    layer = export(client)["semantic_layer"]
    assert any(t["description"] == "ReleaseFixture recording" for t in layer["terms"])
    assert any(
        (e["column_attribute_id"], e["column_id"]) == edge
        and not e["use_in_join_paths"]
        for e in layer["semantic_fks"]
    )
    assert any(
        a["name"] == "ReleaseFixture duration"
        for a in layer["sql_attributes"]["manual"]
    )
    results = client.post(
        "/api/search/global-search", json={"search_term": "ReleaseFixture"}
    ).raise_for_status()
    assert "ReleaseFixture" in results.text
    with closing(sqlite3.connect(home / "ontology.sqlite3")) as db:
        rows = db.execute(
            "SELECT content FROM app_vector v JOIN app_vector_generation g ON v.generation_id=g.id WHERE g.active AND NOT g.stale AND v.content LIKE '%ReleaseFixture%'"
        ).fetchall()
        assert len(rows) >= 2, rows


def check_coverage(client: httpx.Client) -> None:
    result = client.post(
        "/api/question-entity-coverage",
        json={"question": "How many tracks are there?"},
    ).raise_for_status()
    grade = result.json()["data"]
    # The fixture emits identical embeddings for indexing and lookup.
    assert grade["coverage"] == 1.0, grade
    assert any(c["id"] and c["attribute"] for c in grade["candidates"]), grade


def verify(directory: Path, model: ModelEndpoint) -> None:
    home = directory / "instance"
    path = directory / "local data #1 – café" / "music.sqlite"
    path.parent.mkdir()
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
        Provider.hold("compile")
        try:
            client.put(TOGGLE, json={"enabled": True}).raise_for_status()
            assert Provider.entered.wait(45)
            assert client.get(STATUS).json()["sources"]["music"] == "compilation"
            service.stop()
            service.stop()
        finally:
            Provider.release()

    Provider.hold("documentation")
    with (
        OntologyService(
            data_dir=home, port=0, reasoning=model, embedding=model
        ) as service,
        closing(login(service)) as client,
    ):
        try:
            service.wait_until_queryable(timeout=90)
            assert Provider.entered.wait(45)
            [draft] = (
                client.get("/api/documentation").raise_for_status().json()["sources"]
            )
            assert draft["enabled"] and not draft["include_examples"]
            assert draft["state"] == "documentation" and draft["query_state"] == "ready"
            ask(client, "How many tracks are there?", TRACKS, {"tracks": 3503})
            client.post(
                "/api/documentation/refresh",
                json=dict(database_name="music", enabled=False),
            ).raise_for_status()
            assert client.get("/api/health").json()["queryable"]
        finally:
            Provider.release()
        with closing(sqlite3.connect(home / "ontology.sqlite3")) as db:
            assert db.execute(
                "SELECT COUNT(*),COUNT(DISTINCT name) FROM catalog_table"
            ).fetchone() == (11, 11)
        cancel(client)
        service.wait_until_queryable(timeout=90)
        assert client.get("/api/health").json()["queryable"]
        check_coverage(client)
        transcript = ask(client, "How many tracks are there?", TRACKS, {"tracks": 3503})
        client.post(
            "/api/semantic-compilation/reindex?database_name=music"
        ).raise_for_status()
        service.wait_until_queryable(timeout=90)
        ask(client, "What is the invoice total?", TOTAL, {"total": 2328.6})
        ask(
            client,
            "Which artist has the most tracks?",
            ARTIST,
            {"artist": "Iron Maiden", "tracks": 213},
        )
        edge = edit_model(client)
        read_model(client, home, edge)

    with (
        OntologyService(
            data_dir=home, port=0, reasoning=model, embedding=model
        ) as service,
        closing(login(service)) as client,
    ):
        service.wait_until_queryable(timeout=90)
        read_model(client, home, edge)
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
            sources=[source_url("sqlite", p) for p in (unavailable, path)],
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
