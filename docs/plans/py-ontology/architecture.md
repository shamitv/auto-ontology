<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Py-Ontology architecture

*Proposed · [Design choices](design-choices.md) · [Implementation plan](implementation-plan.md)*

An analyst with Python and a browser should be able to start Auto-Ontology
in an empty directory, sign in, connect a database and ask a question. A
Python caller should be able to run the same application unattended. The
package owns its web server, workers and SQLite database. The caller supplies
the models and the data to analyze.

This proposal supersedes the [native wheel design](../native-pip-package/architecture.md).
It replaces the [current deployment](../../architecture.md) in stages. The
commands and interfaces below describe the target release. One wheel and
one source archive target CPython 3.12 and 3.13 on Linux, macOS and native
Windows. See [platform coverage](release-candidate.md#platform-coverage)
for required and advisory checks.

## Start an instance

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install py-ontology
py-ontology start
```

On Windows, use the [PowerShell commands](pypi.md#windows-powershell).
Omit `--data-dir` and `--port` to use the defaults shown here.

On first start, collect the administrator email and prompt twice for a hidden
password. Initialize the instance, print its URL and run in the foreground.
Open `http://127.0.0.1:3010` and sign in. In **Settings → Models**, test and
save the chat and embedding endpoints. In **Settings → Connections**, test
a source, review the ingestion scope and save it. A first run needs no model key,
source database, database server, container runtime, Node.js or checkout.
Ctrl+C stops the instance and preserves its state.

For repeatable runs, use `py-ontology start --config ontology.toml` with
optional `--data-dir`, `--host`, `--port` and `--log-level` overrides.
The [model flags](local-api.md#command-line-flags) override reasoning and
embedding settings. The embedding flags also apply to `py-ontology reindex`.
Use a loopback host. The package targets a single local machine. It does
not expose an unauthenticated setup page on the network.

### Python service

Expose `OntologyService` and `ModelEndpoint` from `py_ontology`. Keep
`auto_ontology` as the implementation namespace. The following example
starts a fresh, fully configured instance from environment-supplied values.
Use a different file for a SQLite source and the application's own database.

```python
import os
from py_ontology import ModelEndpoint, OntologyService


def main() -> None:
    with OntologyService(
        data_dir="./ontology-data",
        port=3010,
        admin_email=os.environ["AUTO_ONTOLOGY_ADMIN_EMAIL"],
        admin_password=os.environ["AUTO_ONTOLOGY_ADMIN_PASSWORD"],
        reasoning=ModelEndpoint(
            endpoint=os.environ["REASONING_ENDPOINT"],
            model=os.environ["REASONING_MODEL"],
            api_key=os.getenv("REASONING_API_KEY"),
        ),
        embedding=ModelEndpoint(
            endpoint=os.environ["EMBED_ENDPOINT"],
            model=os.environ["EMBED_MODEL"],
            api_key=os.getenv("EMBED_API_KEY"),
        ),
        sources=[os.environ["SOURCE_URL"]],
    ) as service:
        print(service.url)
        service.wait_until_queryable(timeout=1800)
        service.wait()


if __name__ == "__main__":
    main()
```

| Interface | Contract |
| --- | --- |
| `start()` or context entry | Acquire the instance lock, migrate, bootstrap and return once the web application is ready. Clean up on partial failure. |
| `url` | Return the actual browser origin, including the selected port. |
| `wait_until_queryable(timeout=...)` | Wait for a usable source, completed compilation and a compatible searchable index. Report missing setup, failed jobs, worker exit or timeout with the affected source and stage. |
| `wait()` | Block until shutdown or propagate an unexpected server failure. |
| `stop()` or context exit | Stop accepting work, drain or cancel jobs, close database handles, reap children and release the lock. Repeated calls are safe. |

### Configuration

The CLI and Python resolve explicit arguments first, then environment,
TOML, saved UI values and defaults. Each model endpoint and its credentials
form a unit. A model-only CLI override reuses the active environment or
TOML endpoint and key. Changing the URL requires a model ID and drops the
previous key. The UI marks startup settings as managed and masks secrets.
An externally supplied source list replaces the saved list for that run.
Use one effective list for connection tests, ingestion, query execution and
background workers.

| Input | Environment or default | Required when |
| --- | --- | --- |
| Instance directory | `PY_ONTOLOGY_DATA_DIR`. Windows defaults to `%LOCALAPPDATA%\py-ontology`, Linux and macOS to `$XDG_DATA_HOME/py-ontology` or `~/.local/share/py-ontology` | Created automatically on launch |
| Host, port and log level | `PY_ONTOLOGY_HOST`, `PY_ONTOLOGY_PORT`, `PY_ONTOLOGY_LOG_LEVEL`, default `127.0.0.1`, `3010`, `INFO` | Optional |
| Bootstrap admin | `AUTO_ONTOLOGY_ADMIN_EMAIL`, `AUTO_ONTOLOGY_ADMIN_PASSWORD` | Once per new instance. Unattended first launch requires both. |
| Reasoning chat | `REASONING_ENDPOINT`, `REASONING_MODEL`, `REASONING_API_KEY` | Before compilation and chat |
| Non-reasoning chat | Corresponding `NON_REASONING_*` settings | Optional, inherits the reasoning endpoint as a unit |
| [SQL reviewer](local-api.md#choose-an-sql-reviewer) | `REVIEWER_ENDPOINT`, `REVIEWER_MODEL`, `REVIEWER_API_KEY`, `REVIEWER_THINKING` | Optional override. Each SQL review defaults to the model that generated the proposal. |
| Embeddings | `EMBED_ENDPOINT`, `EMBED_MODEL`, `EMBED_API_KEY` | Before indexing and retrieval |
| Reranking | `RERANK_ENABLED` and `RERANK_*` | Disabled unless explicitly enabled and configured |
| Source connections | `CONNECTION_STRINGS`, a list of URLs in TOML or Python, or UI-managed connections | At least one tested source before ingestion |

Accept OpenAI-compatible endpoints, including local servers that require no
API key. Require credentials only for providers that use them. Keep the
existing `DEFAULT_MODELS_*` shared settings for explicit configurations.
Require a distinct embedding model selection. Never infer a remote provider
from a key prefix or send a probe to an unconfigured endpoint.

An example TOML file for local models can omit all credentials. The model
identifiers and source path below are placeholders.

```toml
data_dir = "./ontology-data"
port = 3010
sources = ["sqlite:////absolute/path/to/chinook.sqlite"]

[reasoning]
endpoint = "http://127.0.0.1:8080/v1"
model = "chat-model"

[embedding]
endpoint = "http://127.0.0.1:8081/v1"
model = "embedding-model"
```

For a local SQLite or DuckDB source, use a file URL with the connector
scheme and percent-encode special characters. For example, the Windows
path `C:\My Data\sales.sqlite` becomes `sqlite:///C:/My%20Data/sales.sqlite`.
In the browser, enter the native absolute path. Keep file sources on
a local drive.

Resolve relative TOML paths against the configuration file's directory.
Resolve explicit CLI and Python paths against the caller's working directory.
Read only an explicitly selected configuration file. Never search for the
repository's `.env` in an installed application.

## Runtime boundaries

```mermaid
flowchart TB
    caller["CLI or Python caller"]
    browser["Browser"]
    subgraph local["One Py-Ontology instance"]
        app["FastAPI and Uvicorn on loopback"]
        assets["Compiled React UI"]
        auth["Sessions, permissions and ownership"]
        api["Catalog, settings, semantic and chat APIs"]
        jobs["Ingestion and compilation schedulers"]
        chat["Cancellable chat processes"]
        retrieval["Filtered NumPy cosine search"]
        db[("Application SQLite database")]
        connectors["Read-only source connectors"]
    end
    source[("User databases or files")]
    models["Configured model endpoints"]
    caller -->|start and stop| app
    browser <-->|one origin| app
    app --> assets
    app --> auth
    auth --> api
    auth --> db
    api --> db
    api --> jobs
    api <-->|stream and cancel| chat
    jobs --> db
    jobs --> retrieval
    chat --> retrieval
    retrieval --> db
    jobs --> connectors
    chat --> connectors
    connectors --> source
    chat --> models
    jobs --> models
```

The application has one browser-facing listener. FastAPI serves the UI and
the authenticated `/api/` routes. A single scheduler owner starts ingestion,
semantic compilation and the existing background jobs in the application
lifespan. The chat worker pool retains process isolation for cancellation.
Workers open their own SQLite connections. No internal HTTP service, message
broker or second public port is required.

### What lives where

| Location | Contents and lifetime |
| --- | --- |
| Installed distribution | Read-only Python modules, compiled UI, compressed UI sources, SQLite migrations, runtime resources and notices |
| Instance directory | Private `ontology.sqlite3`, SQLite sidecar files, lock, protected key file, backups and any persisted upload data. Survives venv removal. |
| Source databases | User-owned records. Query through the selected connector using read-only credentials or file access. Never run application migrations against a source. |
| Model providers | Receive requests only for configured roles. Show the administrator which endpoints will receive prompts, schema information and sample values before ingestion. |

Keep application state on a local filesystem. Linux and macOS use POSIX
owner checks, file modes and `flock`. Windows uses NTFS access control
lists and `LockFileEx`. The Windows instance directory must restrict access
to its owner, SYSTEM and local Administrators, with permissions inherited
by new files. Let the application create it. The parent passes a private
control socket to the server by file descriptor on POSIX and by sharing
the socket with the child process on Windows. Closing that channel signals
the server to stop.

Keep SQLite, backup and key files outside the static file root. Reject any
file source that resolves to private instance state, including aliases.

## From sign-in to an answer

1. **Start.** Acquire the data-directory lock, validate the port and packaged
   assets, initialize or upgrade SQLite and create the first administrator.
   Existing accounts keep their passwords and roles across restarts.
2. **Configure.** The administrator tests the chat model's tool calls and
   structured output, probes the embedding model and tests source access.
   Save validated settings. A failed change leaves the working configuration
   intact. Rebuild cached clients and refresh workers when settings change.
3. **Ingest.** Read schemas, keys, allowed tables and selected samples through
   the [source registry](../../../auto_ontology/connectors/registry.py).
   Persist the catalog, then compile semantic definitions and index their
   embeddings. Show progress and independent failures for each source.
4. **Query.** Resolve the caller and conversation ownership, retrieve relevant
   metadata and terms, generate and validate SQL, execute against the selected
   source and stream events to the browser. Preserve cancellation, history,
   SQL and result rows. The internal SQLite dialect never determines which SQL
   dialect the source receives.
5. **Edit and restart.** Re-embed changed definitions. Preserve reviewed edits
   during reingestion. After restart, reconcile interrupted jobs and reuse
   completed work whose source and model identities still match.

### Readiness

| Signal | Meaning |
| --- | --- |
| `GET /api/health/live` | The web process is responding. |
| `GET /api/health` | SQLite and the packaged schema are usable. The login and setup screens work even with no configured models or sources. |
| Authenticated setup and compilation status | Show missing settings, validation failures, pending work, reindex requirements and query readiness by source. The Python wait method uses the same status logic. |

Missing model settings or a failed source must leave the settings UI
available. Do not report an empty search result as a successful answer when
the required index is unavailable.

See the [implementation phases and release checks](implementation-plan.md)
for the supported workflows and the transition from existing deployments.
