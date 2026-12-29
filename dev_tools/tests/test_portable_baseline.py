# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Data and HTTP contracts to preserve while replacing the application store."""

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from auto_ontology.server.users.permissions import permissions_for_role
from dev_tools.fixtures.build_sqlite_fixtures import SQL_DIR

ROOT = Path(__file__).resolve().parents[2]


def _operations(spec: str) -> dict[tuple[str, str], dict[str, Any]]:
    document = json.loads((ROOT / "docs/openapi" / spec).read_text())
    return {
        (method, re.sub(r"\{[^}]+\}", "{}", path)): operation
        for path, item in document["paths"].items()
        for method, operation in item.items()
        if method
        in {"get", "put", "patch", "post", "delete", "head", "options", "trace"}
    }


def test_gateway_inventory() -> None:
    public = _operations("auto-ontology-api.json")
    backend = _operations("backend.json")
    standalone = _operations("py-ontology-api.json")
    slack = {key for key in public if key[1].startswith("/api/slack/")}
    assert len(public.keys() - slack) == 150
    assert len(slack) == 10
    assert slack <= backend.keys()
    assert slack.isdisjoint(standalone)
    for key in slack:
        action = "read" if key[0] == "get" else "manage"
        assert public[key]["x-auto-ontology-permissions"] == {
            "slackConnection": [action]
        }
    coverage = ("post", "/api/question-entity-coverage")
    assert coverage in public.keys() & backend.keys()
    assert coverage in standalone
    assert len(public.keys() - backend.keys()) == 42
    assert backend.keys() - public.keys() == {
        ("get", "/api/sql-attributes"),
        ("post", "/api/semantic-compilation/trigger"),
    }
    assert {
        key
        for key in public.keys() & backend.keys()
        if not public[key]["x-auto-ontology-proxied"]
    } == {
        ("get", "/api/chat/watch"),
        ("post", "/api/chat/cancel"),
        ("post", "/api/chat/completions"),
    }
    ingestion = _operations("ingestion.json")
    assert len(ingestion) == 8
    assert ("post", "/slack/sync") in ingestion


def test_public_access_is_explicit() -> None:
    public = _operations("auto-ontology-api.json")
    grants = {k: v["x-auto-ontology-permissions"] for k, v in public.items()}
    assert {k for k, value in grants.items() if value == "public"} == {
        ("get", "/api/auth/{}"),
        ("post", "/api/auth/{}"),
        ("get", "/api/health"),
        ("post", "/api/invitations/{}/accept"),
        ("get", "/api/sso-providers"),
    }
    roles = json.loads((ROOT / "auto_ontology/server/users/access.json").read_text())
    for role, resources in roles.items():
        assert set(permissions_for_role(role)) == {
            f"{resource}:{action}"
            for resource, actions in resources.items()
            for action in actions
        }
    assert grants["post", "/api/connections"] == {"connection": ["manage"]}
    assert "connection:manage" not in permissions_for_role("viewer")
    assert "connection:manage" in permissions_for_role("admin")
    assert "chat:use" in permissions_for_role("viewer")
    slack_grants = {"slackConnection:read", "slackConnection:manage"}
    assert slack_grants <= set(permissions_for_role("admin"))
    assert slack_grants.isdisjoint(permissions_for_role("viewer"))


def test_catalog_baseline_is_available_offline() -> None:
    golden = json.loads(
        (ROOT / "auto_ontology/dal/tests/golden/dal_reads.json").read_text()
    )
    assert not golden["errors"]
    rows = golden["results"]
    assert len(rows) >= 122
    assert (
        len(rows["terms.fetch_all_terms[admin]"])
        > len(rows["terms.fetch_all_terms[scoped]"])
        > 0
    )
    assert rows["terms.fetch_all_terms[none]"] == []


def test_chinook_source_reference(tmp_path: Path) -> None:
    source = tmp_path / "chinook.sqlite"
    with sqlite3.connect(source) as db:
        db.executescript((SQL_DIR / "chinook.sql").read_text(encoding="utf-8-sig"))
        assert db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone() == (11,)
        assert db.execute("SELECT count(*) FROM Track").fetchone() == (3503,)
        assert db.execute("SELECT round(sum(Total),2) FROM Invoice").fetchone() == (
            2328.60,
        )
        assert db.execute("""
            SELECT Artist.Name, count(*) AS tracks
            FROM Track JOIN Album USING (AlbumId) JOIN Artist USING (ArtistId)
            GROUP BY Artist.ArtistId ORDER BY tracks DESC, Artist.Name LIMIT 1
        """).fetchone() == ("Iron Maiden", 213)
