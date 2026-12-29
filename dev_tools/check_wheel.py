# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run with the installed interpreter in isolated mode, outside the checkout."""

import json
import re
import shutil
import signal
import sqlite3
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Thread
from contextlib import closing, redirect_stdout
from io import StringIO
import sys
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import httpx

import py_ontology
from auto_ontology.dal import local_migrations, session
from auto_ontology.dal.schema_version import head_revision
from auto_ontology.infra.feature_flags import load_registry
from auto_ontology.semantic.domain import load_system_prompt
from auto_ontology.server.users.permissions import permissions_for_role


class _Endpoint(BaseHTTPRequestHandler):
    last_batch = Event()
    proceed = Event()

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        assert self.path == "/v1/embeddings"
        assert not self.headers.get("Authorization")
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert request["model"] == "wheel-fixture"
        # Interrupt the first run with the final request still outstanding.
        if (
            len(request["input"]) == 1
            and "question: Author?" in request["input"][0]
            and not self.proceed.is_set()
        ):
            if sys.platform == "win32":
                import _thread

                # Headless runners may have no console to receive Ctrl+Break.
                # Schedule the same Python handler, then unblock the HTTP read.
                _thread.interrupt_main(signal.SIGBREAK)
            else:
                self.last_batch.set()
                self.proceed.wait(timeout=15)
            return
        vectors = [
            {"index": i, "embedding": [3.0, 4.0]}
            for i, _ in enumerate(request["input"])
        ]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"data": vectors}).encode())


def _interrupt_reindex(command: list[str]) -> None:
    if sys.platform == "win32":
        from py_ontology.cli import main

        # TerminateProcess skips cleanup. Let the fixture interrupt the CLI
        # on this thread, then use the installed launcher to inspect and resume.
        with redirect_stdout(StringIO()) as progress:
            assert main(command[1:]) == 130
        assert "32/33  building" in progress.getvalue()
    else:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        ) as process:
            try:
                assert _Endpoint.last_batch.wait(timeout=40), "No final batch"
                process.terminate()
                output, errors = process.communicate(timeout=10)
                assert process.returncode == 130, errors
                assert "32/33  building" in output
            finally:
                if process.poll() is None:
                    process.kill()


def _check_reindex(directory: Path) -> None:
    from auto_ontology.dal import conversation_uploads
    from auto_ontology.dal import schema as s
    from auto_ontology.retrieval.conversation.search import search_turns
    from py_ontology._storage import open_storage

    with open_storage(directory):
        session.store().query_write(
            s.catalog_database.insert().values(id="db", name="memory")
        )
        started = conversation_uploads.start_upload(
            database_name="memory",
            conversation_id="chat",
            file_name="chat.txt",
            size_bytes=512,
            uploaded_by="reader",
            replace=False,
        )
        # One complete batch and one outstanding turn when interrupted.
        session.store().query_write(
            s.conversation.insert().values(
                [
                    dict(
                        database_id="db",
                        conversation_id="chat",
                        source="chat",
                        question="Author?",
                        answer="Ada",
                        turn_index=i,
                    )
                    for i in range(33)
                ]
            )
        )
        conversation_uploads.finish_ingest(started.upload, turns=33)
    config = directory / "ontology.toml"
    command = [
        str(
            Path(sys.executable).with_name(
                "py-ontology.exe" if sys.platform == "win32" else "py-ontology"
            )
        ),
        "reindex",
        "--config",
        str(config),
        "--database",
        "memory",
    ]
    with HTTPServer(("127.0.0.1", 0), _Endpoint) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        config.write_text(
            f'data_dir = "."\n[embedding]\nmodel = "original"\nendpoint = "{endpoint}"\n',
            encoding="utf-8",
        )
        # Change only the model, then resume with both CLI flags. Both runs
        # must select the same index without rewriting the configured model.
        override = [*command, "--embed-model", "wheel-fixture"]
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            try:
                _interrupt_reindex(override)
            finally:
                _Endpoint.proceed.set()
            assert "32/33  interrupted" in subprocess.check_output(
                override + ["--status"], text=True, timeout=40
            )
            resumed = subprocess.check_output(
                [*override, "--embed-endpoint", endpoint], text=True, timeout=40
            )
            assert "32/33  building" in resumed.splitlines()[0]
            assert "Published 33 vectors" in resumed
            with open_storage(
                directory,
                py_ontology.ModelEndpoint(endpoint, "wheel-fixture"),
            ):
                assert not search_turns("author", database_name="memory", owner="other")
                hits = search_turns("author", database_name="memory", owner="reader")
                assert hits[0].answer == "Ada"
        finally:
            server.shutdown()
            thread.join()
    assert "33/33  ready" in subprocess.check_output(
        override + ["--status"], text=True, timeout=40
    )
    assert "33/33  stale" in subprocess.check_output(
        command + ["--status"], text=True, timeout=40
    )


def check_restore(instance: Path) -> None:
    """Start an earlier install's private store and verify its original data."""
    with py_ontology.OntologyService(
        data_dir=instance,
        port=0,
        admin_email="owner@example.org",
        admin_password="private-password",
    ) as service:
        with httpx.Client(base_url=service.url, trust_env=False) as client:
            client.post(
                "/api/auth/sign-in/email",
                json={"email": "owner@example.org", "password": "private-password"},
            ).raise_for_status()
    with closing(sqlite3.connect(instance / "ontology.sqlite3")) as db:
        assert db.execute(
            "SELECT value FROM app_configuration WHERE key='probe'"
        ).fetchone() == ("kept",)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            local_migrations.head(),
        )


def _check_view_lineage() -> None:
    # Exercise the installed parser, including when a resolver chooses a
    # newer compatible release than the one in the repository lockfile.
    from py_ontology.documentation.provider import Relation
    from py_ontology.documentation.views import analyze

    objects = {
        "a": Relation(
            "a",
            "main",
            "reading",
            "reading",
            "table",
            {"site": "s", "amount": "a1"},
            (),
        ),
        "v": Relation(
            "v", "main", "summary", "summary", "view", {"site": "s2", "total": "t"}, ()
        ),
    }
    sql = "CREATE VIEW summary AS SELECT site, SUM(amount) AS total FROM reading GROUP BY site"
    view = analyze(objects, {"v": sql})["v"]
    assert view.facts["status"] == "resolved" and view.facts["grain"] == "group"
    assert view.field("total")["origins"] == [objects["a"].reference("amount")]
    union = analyze(
        objects, {"v": sql + " UNION ALL SELECT site, amount FROM reading"}
    )["v"]
    assert union.facts["status"] == "resolved"
    assert union.field("total")["operation"].startswith("union")
    hidden = analyze({"v": objects["v"]}, {"v": sql})["v"]
    assert (
        hidden.facts["status"] == "unresolved" and not hidden.field("total")["origins"]
    )


def main() -> None:
    _check_view_lineage()
    assert (
        Path(py_ontology.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    )
    assert py_ontology.__version__ == version("py-ontology")
    assert find_spec("langchain_postgres") is None
    assert find_spec("pgvector") is None
    assert head_revision()
    assert load_registry()
    assert load_system_prompt()
    assert "connection:manage" in permissions_for_role("admin")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "ontology.sqlite3"
        # Exercise an actual upgrade using only the installed package.
        with session.local_store(path) as engine:
            local_migrations.upgrade(engine, "local_002_application")
            session.store().query_write(
                "INSERT INTO app_configuration (key,value) VALUES ('probe','kept')"
            )
        service = py_ontology.OntologyService(
            data_dir=directory,
            port=0,
            admin_email="owner@example.org",
            admin_password="private-password",
        )
        with service:
            with urlopen(service.url + "/api/health", timeout=5) as response:
                health = json.load(response)
            assert health["status"] == "ok"
            assert health["version"] == py_ontology.__version__
            assert health["queryable"] is False
            with urlopen(service.url, timeout=5) as response:
                assert py_ontology.__version__ in response.read().decode("utf-8")
            with httpx.Client(base_url=service.url, trust_env=False) as browser:
                html = browser.get(
                    "/settings/connections", headers={"Accept": "text/html"}
                )
                assert (
                    html.status_code == 200
                    and html.headers["cache-control"] == "no-cache"
                )
                assert html.text == browser.get("/").text
                scripts = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html.text)
                assert any(path.endswith(".js") for path in scripts)
                assert any(path.endswith(".css") for path in scripts)
                for asset in scripts:
                    response = browser.get(asset)
                    assert response.is_success
                    assert "immutable" in response.headers["cache-control"]
                    assert (
                        "javascript" if asset.endswith(".js") else "text/css"
                    ) in response.headers["content-type"]
                    assert not browser.head(asset).content
                assert (
                    browser.get("/favicon.svg")
                    .headers["content-type"]
                    .startswith("image/svg+xml")
                )
                for excluded in (
                    "/not-a-page",
                    "/assets/missing.js",
                    "/api/not-an-operation",
                    "/sources/manifest.json",
                    "/sources/frontend-" + py_ontology.__version__ + ".tar.gz",
                    "/settings.key",
                    "/ontology.sqlite3",
                    "/backups/test",
                    "/uploads/test",
                    "/.env",
                    "/.vite/manifest.json",
                ):
                    assert (
                        browser.get(
                            excluded, headers={"Accept": "text/html"}
                        ).status_code
                        == 404
                    ), excluded
                assert (
                    browser.get(
                        "/api/users", headers={"X-Auto-Ontology-User-Id": "forged"}
                    ).status_code
                    == 401
                )
                result = browser.post(
                    "/api/auth/sign-in/email",
                    json={"email": "owner@example.org", "password": "private-password"},
                )
                assert result.status_code == 200
                assert result.json()["user"]["role"] == "admin"
                assert (
                    browser.post("/api/api-tokens", json={"name": "demo"}).status_code
                    == 403
                )
                browser.headers["X-CSRF-Token"] = result.json()["csrf_token"]
                token = browser.post("/api/api-tokens", json={"name": "demo"}).json()
                assert browser.post("/api/auth/sign-out").status_code == 200
                assert browser.get("/api/users").status_code == 401
        # First-run credentials are unnecessary on restart.
        with py_ontology.OntologyService(data_dir=directory, port=0) as reopened:
            with httpx.Client(base_url=reopened.url, trust_env=False) as script:
                script.headers["X-API-Key"] = token["token"]
                assert script.get("/api/health").json()["status"] == "ok"
                assert script.get("/api/datasources/dbs").status_code == 200
                assert script.get("/api/users").status_code == 403
        with closing(sqlite3.connect(path)) as db:
            assert (
                db.execute("PRAGMA application_id").fetchone()[0]
                == local_migrations.APPLICATION_ID
            )
            assert (
                db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
                == local_migrations.head()
            )
            assert db.execute(
                "SELECT value FROM app_configuration WHERE key='probe'"
            ).fetchone() == ("kept",)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert len(list((Path(directory) / "backups").glob("*.sqlite3"))) == 1
        if len(sys.argv) > 1:
            handoff = Path(sys.argv[1])
            if handoff.exists():
                check_restore(handoff)
                recovered = Path(directory) / "recovered"
                recovered.mkdir(mode=0o700)
                (backup,) = (handoff / "backups").glob("*.sqlite3")
                shutil.copy2(backup, recovered / "ontology.sqlite3")
                check_restore(recovered)
            else:
                handoff.mkdir(mode=0o700)
                shutil.copytree(directory, handoff, dirs_exist_ok=True)
        _check_reindex(Path(directory))
    print(f"py-ontology {py_ontology.__version__}")


if __name__ == "__main__":
    main()
