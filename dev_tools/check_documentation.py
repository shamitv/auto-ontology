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
        order = json.loads(layout.read_text(encoding="utf-8")) if layout else None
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


def _fingerprint(source: Path) -> str:
    """Hash schema, storage classes and values, including BLOBs, in scan order."""
    digest = sha256()
    with closing(
        sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("BEGIN")
        schema = db.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type,name"
        ).fetchall()
        digest.update(repr(schema).encode())
        for kind, name, *_ in schema:
            if kind != "table" or name.startswith("sqlite_"):
                continue
            digest.update(repr(name).encode())
            for row in db.execute(f"SELECT * FROM {_quote(name)} NOT INDEXED"):
                digest.update(repr(row).encode())
                digest.update(b"\n")
    return digest.hexdigest()


_SCOPE = {"database_name": "sample"}
_PREFIX = "/api/documentation/"


def _read(client: httpx.Client, resource: str) -> dict:
    return client.get(_PREFIX + resource, params=_SCOPE).raise_for_status().json()


def _downloads(client: httpx.Client, out: Path) -> None:
    check = client.get(_PREFIX + "preflight", params=_SCOPE)
    _save(out / "preflight.json", check.json())
    expected = {}
    if check.is_success and "revision" in check.json():
        expected["revision"] = check.json()["revision"]
    for fmt, suffix in (("native", "yaml"), ("ossie", "zip")):
        response = client.post(
            _PREFIX + "export", json=dict(_SCOPE, format=fmt, **expected)
        )
        if response.is_success:
            (out / f"docs.{suffix}").write_bytes(response.content)
        else:
            _save(
                out / f"blocked-{fmt}.json",
                dict(status=response.status_code, error=response.json()),
            )


def _document(client: httpx.Client, out: Path, examples: bool, observe: bool) -> dict:
    if not observe:
        client.post(
            _PREFIX + "refresh",
            json=dict(_SCOPE, enabled=True, include_examples=examples),
        ).raise_for_status()
    deadline = monotonic() + 2400
    ids = set()
    while monotonic() < deadline:
        source = (
            client.get("/api/documentation").raise_for_status().json()["sources"][0]
        )
        state = source["state"]
        data = _read(client, "dictionary")
        info = data["run"] or {}
        status = info.get("status")
        if info:
            ids.add(info["id"])
        if state == "ready" and status in {"complete", "partial", "stale", "failed"}:
            break
        if state == "failed" or len(ids) > 1:
            _save(out / "failure.json", source)
            raise RuntimeError("The source failed or repeated documentation")
        sleep(3)
    else:
        raise TimeoutError("Dictionary did not finish")
    _save(out / "definitions.json", data)
    _save(out / "source.json", source)
    if status == "stale":
        raise RuntimeError("Source changed during the run")
    return info


def _viewer(client: httpx.Client, out: Path, concepts: bool) -> None:
    email, password = "viewer@example.org", secrets.token_urlsafe(24)
    invite = (
        client.post("/api/invitations", json={"email": email}).raise_for_status().json()
    )
    token = invite["url"].rsplit("/", 1)[-1]
    with httpx.Client(base_url=client.base_url, trust_env=False, timeout=180) as viewer:
        viewer.post(
            f"/api/invitations/{token}/accept", json={"password": password}
        ).raise_for_status()
        viewer.post(
            "/api/auth/sign-in/email", json=dict(email=email, password=password)
        ).raise_for_status()
        _save(out / "viewer.json", _read(viewer, "dictionary"))
        if concepts:
            _save(out / "viewer-concepts.json", _read(viewer, "concepts"))


def _concept_actions(client: httpx.Client, items: list[dict]) -> list[dict]:
    choices = [
        i["id"]
        for i in items
        if i["proposed"]
        and len(i["proposed"]["links"]) > 1
        and i["status"] not in {"unresolved", "stale"}
    ]
    results = []
    for pos, action in enumerate(("approve", "reject", "edit", "restore")):
        index = int(pos == 1)
        if index >= len(choices):
            results.append(dict(action=action, status="missing"))
            continue
        item = next(
            i for i in _read(client, "concepts")["items"] if i["id"] == choices[index]
        )
        body = dict(
            _SCOPE,
            action=action,
            **{k: item[k] for k in ("id", "version", "published_version")},
        )
        if action == "edit":
            original = item["published"] or item["proposed"]
            body.update(
                name=original["name"],
                definition="Reviewed definition. " + original["definition"],
                keep_links=list(range(len(original["links"]))),
            )
        response = client.post(_PREFIX + "concepts/decision", json=body)
        results.append(
            dict(
                action=action,
                id=item["id"],
                status=response.status_code,
                detail=response.json(),
            )
        )
    return results


def _decide(
    client: httpx.Client,
    service: OntologyService,
    out: Path,
    script: Path,
    concepts: bool,
) -> None:
    out.mkdir(mode=0o700)
    results = []
    for entry in json.loads(script.read_text(encoding="utf-8")):
        items = _read(client, "dictionary")["items"]
        item = next(
            (
                i
                for i in items
                if i["kind"] != "rule"
                and (i["table"], i["column"]) == (entry["table"], entry.get("column"))
            ),
            None,
        )
        action = entry["action"]
        if not item or action == "pending":
            results.append(
                dict(action=action, status="missing" if not item else "pending")
            )
            continue
        body = dict(
            _SCOPE, action=action, target_id=item["target_id"], version=item["version"]
        )
        if action == "edit":
            body["text"] = entry["text"]
        start = monotonic()
        response = client.post(_PREFIX + "decision", json=body)
        if response.is_success and response.json()["indexing"]:
            service.wait_until_queryable(timeout=2400)
        results.append(
            dict(
                action=action,
                status=response.status_code,
                detail=response.json(),
                elapsed=round(monotonic() - start, 3),
            )
        )
    _save(out / "decisions.json", results)
    model = client.post("/api/model/export", json={}).raise_for_status().content
    (out / "model.yaml").write_bytes(model)
    _save(out / "definitions.json", _read(client, "dictionary"))
    if concepts:
        _save(
            out / "concept-decisions.json",
            _concept_actions(client, _read(client, "concepts")["items"]),
        )
        _save(out / "concepts.json", _read(client, "concepts"))
        if yaml.safe_load(model) != yaml.safe_load(
            client.post("/api/model/export", json={}).raise_for_status().content
        ):
            raise RuntimeError("Concept approval changed the canonical model")
    _downloads(client, out)
    _viewer(client, out, concepts)


def run(
    source: Path,
    out: Path,
    *,
    document: bool,
    examples: bool,
    bare: bool,
    layout: Path | None,
    observe: bool = False,
    decisions: Path | None = None,
) -> None:
    if not sys.flags.isolated or not Path(
        py_ontology.__file__
    ).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Run with the installed wheel's Python and -I")
    if (examples or decisions or observe) and not document:
        raise ValueError("--include-examples requires --document")
    reasoning, embed = _endpoint("REASONING"), _endpoint("EMBED")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    fixture = out / "sample.sqlite"
    _copy(source, fixture, bare, layout)
    fingerprint = _fingerprint(fixture)
    if not bare and _fingerprint(source) != fingerprint:
        raise RuntimeError("Backup differs from the reference")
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
            sources=[fixture.resolve().as_uri().replace("file:", "sqlite:", 1)],
            rerank_enabled=False,
            **({"documentation_examples": examples} if observe else {}),
        ) as service,
        httpx.Client(base_url=service.url, trust_env=False, timeout=180) as client,
    ):
        auth = client.post(
            "/api/auth/sign-in/email", json=dict(email=email, password=password)
        )
        client.headers["X-CSRF-Token"] = auth.raise_for_status().json()["csrf_token"]
        service.wait_until_queryable(timeout=2400)
        ready = round(monotonic() - start, 3)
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
            base_elapsed=ready,
            automatic=observe,
            fingerprint=fingerprint,
            bare=bare,
            examples=examples,
        )
        if document:
            started = monotonic()
            info = _document(client, out, examples, observe)
            report.update(
                status=info["status"],
                complete_elapsed=round(monotonic() - start, 3),
                usage=info["usage"],
                docs_elapsed=round(monotonic() - started, 3),
            )
            final = client.post("/api/model/export", json={}).raise_for_status().content
            if yaml.safe_load(final) != yaml.safe_load(exported):
                raise RuntimeError("Drafting changed the canonical model")
            _save(out / "run.json", report)
            _downloads(client, out)
            if observe:
                _save(out / "concepts.json", _read(client, "concepts"))
            if decisions:
                _decide(client, service, out / "approved", decisions, observe)
    if (
        sha256(fixture.read_bytes()).hexdigest() != before
        or _fingerprint(fixture) != fingerprint
    ):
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
    parser.add_argument(
        "--observe",
        action="store_true",
        help="Observe automatic drafting without requesting a refresh",
    )
    parser.add_argument(
        "--decisions", type=Path, help="JSON array of post-scoring owner decisions"
    )
    args = parser.parse_args()
    run(
        args.source,
        args.output,
        document=args.document,
        examples=args.include_examples,
        bare=args.bare,
        layout=args.layout,
        observe=args.observe,
        decisions=args.decisions,
    )
