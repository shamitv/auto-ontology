# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Capture a fresh installed-wheel run against a public offline SQLite fixture.

Run once per arm with python -I. The output directory must not exist.
Use --document on both wheels to compare dictionary revisions. Omit it
for an ordinary compilation control. Artifacts include raw catalog exports
and must stay private. No reference answers enter the worker.
"""

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import httpx
import yaml

import py_ontology
from py_ontology import ModelEndpoint, OntologyService


def _endpoint(role: str) -> ModelEndpoint:
    return ModelEndpoint(
        os.environ[role + "_ENDPOINT"],
        os.environ[role + "_MODEL"],
        os.getenv(role + "_API_KEY"),
    )


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _copy(source: Path, dest: Path, bare: bool, layout: Path | None = None) -> None:
    """Read a consistent source snapshot. Only ordinary tables enter a bare copy."""
    with (
        closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db,
        closing(sqlite3.connect(dest)) as target,
    ):
        if not bare:
            if layout:
                raise ValueError("--layout requires --bare")
            db.backup(target)
            return
        db.execute("BEGIN")
        tables = db.execute(
            "SELECT name FROM pragma_table_list WHERE schema='main' "
            "AND type='table' AND name NOT GLOB 'sqlite_*' ORDER BY name"
        ).fetchall()
        if not tables:
            raise ValueError("Expected at least one ordinary table")
        order = json.loads(layout.read_text()) if layout else None
        if order is not None and set(order) != {t for (t,) in tables}:
            raise ValueError("Layout must preserve every table")
        copies = []
        for (name,) in tables:
            table = _quote(name)
            header = db.execute(f"SELECT * FROM {table} LIMIT 0").description
            names = [column[0] for column in header]
            selected = names if order is None else order[name]
            if not isinstance(selected, list) or sorted(selected) != sorted(names):
                raise ValueError("Layout must be a permutation of the source fields")
            fields = ", ".join(map(_quote, selected))
            target.execute(f"CREATE TABLE {table} ({fields})")
            copies.append((table, fields, len(names)))
        for table, fields, width in copies:
            rows = db.execute(f"SELECT {fields} FROM {table} NOT INDEXED")
            marks = ",".join("?" for _ in range(width))
            target.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        target.commit()


def _save(path: Path, data: object) -> None:
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
    )


def _document(client: httpx.Client, out: Path, examples: bool) -> dict:
    scope = {"database_name": "sample"}
    client.post(
        "/api/documentation/refresh",
        json=dict(scope, enabled=True, include_examples=examples),
    ).raise_for_status()
    deadline = monotonic() + 2400
    while monotonic() < deadline:
        sources = client.get("/api/documentation").raise_for_status().json()["sources"]
        state = sources[0]["state"]
        data = (
            client.get("/api/documentation/dictionary", params=scope)
            .raise_for_status()
            .json()
        )
        status = (data["run"] or {}).get("status")
        if state == "ready" and status in {"complete", "partial", "stale"}:
            break
        if state == "failed":
            raise RuntimeError("The source failed during documentation")
        sleep(3)
    else:
        raise TimeoutError("Dictionary did not finish")
    _save(out / "definitions.json", data)
    if status == "stale":
        raise RuntimeError("Source changed during the run")
    _save(
        out / "preflight.json",
        client.get("/api/documentation/preflight", params=scope)
        .raise_for_status()
        .json(),
    )
    for fmt, suffix in (("native", "yaml"), ("ossie", "zip")):
        response = client.post(
            "/api/documentation/export", json=dict(scope, format=fmt)
        )
        (out / f"docs.{suffix}").write_bytes(response.raise_for_status().content)
    return data["run"]


def run(
    source: Path,
    out: Path,
    *,
    document: bool,
    examples: bool,
    bare: bool,
    layout: Path | None,
) -> None:
    if not sys.flags.isolated or not Path(
        py_ontology.__file__
    ).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Run with the installed wheel's Python and -I")
    if examples and not document:
        raise ValueError("--include-examples requires --document")
    reasoning, embed = _endpoint("REASONING"), _endpoint("EMBED")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    fixture = out / "sample.sqlite"
    _copy(source, fixture, bare, layout)
    fixture.chmod(0o400)
    before = sha256(fixture.read_bytes()).hexdigest()
    email, password = "owner@example.org", secrets.token_urlsafe(24)
    start = monotonic()
    with (
        TemporaryDirectory(dir=out) as home,
        OntologyService(
            data_dir=Path(home) / "instance",
            port=0,
            admin_email=email,
            admin_password=password,
            reasoning=reasoning,
            non_reasoning=reasoning,
            embedding=embed,
            sources=["sqlite://" + str(fixture.resolve())],
            rerank_enabled=False,
        ) as service,
        httpx.Client(base_url=service.url, trust_env=False, timeout=180) as client,
    ):
        auth = client.post(
            "/api/auth/sign-in/email", json=dict(email=email, password=password)
        )
        client.headers["X-CSRF-Token"] = auth.raise_for_status().json()["csrf_token"]
        service.wait_until_queryable(timeout=2400)
        exported = client.post("/api/model/export", json={}).raise_for_status().content
        (out / "automatic.yaml").write_bytes(exported)
        reviews = (
            client.get(
                "/api/semantic-compilation/relationship-reviews",
                params={"database_name": "sample"},
            )
            .raise_for_status()
            .json()
        )
        _save(out / "reviews.json", reviews)
        report = dict(
            source=before,
            version=py_ontology.__version__,
            models=[reasoning.model, embed.model],
            base_elapsed=round(monotonic() - start, 3),
            bare=bare,
            examples=examples,
        )
        if document:
            started = monotonic()
            info = _document(client, out, examples)
            report.update(
                status=info["status"],
                usage=info["usage"],
                docs_elapsed=round(monotonic() - started, 3),
            )
            final = client.post("/api/model/export", json={}).raise_for_status().content
            if yaml.safe_load(final) != yaml.safe_load(exported):
                raise RuntimeError("Drafting changed the canonical model")
    if sha256(fixture.read_bytes()).hexdigest() != before:
        raise RuntimeError("Source mutated")
    report.update(elapsed=round(monotonic() - start, 3))
    _save(out / "run.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--document", action="store_true")
    parser.add_argument("--include-examples", action="store_true")
    parser.add_argument("--bare", action="store_true", help="Copy names and data only")
    parser.add_argument(
        "--layout", type=Path, help="Optional JSON column order per table"
    )
    args = parser.parse_args()
    run(
        args.source,
        args.output,
        document=args.document,
        examples=args.include_examples,
        bare=args.bare,
        layout=args.layout,
    )
