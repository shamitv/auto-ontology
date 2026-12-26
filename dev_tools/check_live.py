# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Opt-in model acceptance using only the bundled Chinook test fixture."""

from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

import httpx
from py_ontology import ModelEndpoint, OntologyService

CASES = [
    ("How many tracks are in the Track table?", "SELECT COUNT(*) FROM Track"),
    (
        "What is the sum of all Invoice totals, rounded to two decimal places?",
        "SELECT ROUND(SUM(Total),2) FROM Invoice",
    ),
    (
        "Which artist has the most tracks? Return the artist name and the count of tracks. Break ties by name and return only the first row.",
        """SELECT ar.Name,COUNT(*) FROM Track t JOIN Album al ON al.AlbumId=t.AlbumId
         JOIN Artist ar ON ar.ArtistId=al.ArtistId GROUP BY ar.ArtistId,ar.Name
         ORDER BY COUNT(*) DESC,ar.Name LIMIT 1""",
    ),
]


def endpoint(role: str) -> ModelEndpoint:
    return ModelEndpoint(
        os.environ[role + "_ENDPOINT"],
        os.environ[role + "_MODEL"],
        os.getenv(role + "_API_KEY"),
    )


def ask(client: httpx.Client, question: str, db: sqlite3.Connection, sql: str) -> None:
    response = client.post(
        "/api/chat/completions",
        json=dict(
            question=question,
            target_db="music",
            conversation_id=str(uuid4()),
            prediction=False,
        ),
    )
    lines = response.raise_for_status().text.strip().splitlines()
    assert lines[-1] == "data: [DONE]"
    events = [json.loads(line[6:]) for line in lines[:-1] if line.startswith("data: ")]
    answers = [e["answer"] for e in events if e["type"] == "result"]
    if len(answers) != 1:
        raise RuntimeError("No final result")
    answer = answers[0]
    expected = db.execute(sql).fetchall()
    actual = [tuple(r.values()) for r in json.loads(answer["sql_response_from_db"][0])]
    print(
        json.dumps(
            dict(
                question=question,
                sql=answer["sql_code"],
                rows=actual,
                answer=answer["response"],
            ),
            ensure_ascii=False,
        ),
        flush=True,
    )
    assert actual == expected
    assert db.execute(answer["sql_code"]).fetchall() == expected
    prose = answer["response"].casefold().replace(",", "")
    assert all(str(value).casefold() in prose for value in expected[0])


def run(root: Path) -> None:
    fixture = root / "music.sqlite"
    with closing(sqlite3.connect(fixture)) as db:
        db.executescript(
            (Path(__file__).parent / "fixtures/sql/chinook.sql").read_text(
                encoding="utf-8-sig"
            )
        )
        db.commit()
    before = fixture.read_bytes()
    email = "owner@example.org"
    password = secrets.token_urlsafe(24)
    start = monotonic()
    with (
        OntologyService(
            data_dir=root / "instance",
            port=0,
            admin_email=email,
            admin_password=password,
            reasoning=endpoint("REASONING"),
            non_reasoning=endpoint("REASONING"),
            embedding=endpoint("EMBED"),
            sources=[fixture.resolve().as_uri().replace("file:", "sqlite:", 1)],
            rerank_enabled=False,
        ) as service,
        httpx.Client(base_url=service.url, trust_env=False, timeout=900) as client,
        closing(sqlite3.connect(fixture.as_uri() + "?mode=ro", uri=True)) as db,
    ):
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        login = client.post(
            "/api/auth/sign-in/email", json=dict(email=email, password=password)
        )
        client.headers["X-CSRF-Token"] = login.raise_for_status().json()["csrf_token"]
        last = None
        while True:
            state = (
                client.get("/api/semantic-compilation/status")
                .raise_for_status()
                .json()["sources"]
            )
            if state != last:
                print(round(monotonic() - start), state, flush=True)
                last = state
            try:
                service.wait_until_queryable(timeout=5)
                break
            except TimeoutError:
                if monotonic() - start > 7200:
                    raise
        with closing(
            sqlite3.connect(
                (root / "instance/ontology.sqlite3").as_uri() + "?mode=ro", uri=True
            )
        ) as app:
            assert app.execute("SELECT COUNT(*) FROM catalog_table").fetchone() == (11,)
        failures = []
        for question, sql in CASES:
            try:
                ask(client, question, db, sql)
            except Exception as error:
                print(question, type(error).__name__, flush=True)
                failures.append(question)
        assert before == fixture.read_bytes()
        if failures:
            raise RuntimeError(f"{len(failures)} live reference checks failed")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        run(Path(directory))
