<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Implement Py-Ontology as a standalone PyPI package

*Phases 1–6 implemented · [Phase 7 release checks](release-candidate.md) · [Architecture and user interfaces](architecture.md) · [Design choices](design-choices.md)*

The release is ready when a user can install `py-ontology` into an empty
virtual environment, run `py-ontology start`, sign in and configure the
application in a browser. A Python program can own the same lifecycle.
Both paths must ingest a source, compile and edit an ontology, search it,
answer questions and retain history after restart.

Ship a single Python application with a compiled React UI, its matching UI
source tarball and a private SQLite database. The end user needs no Docker,
Podman, Kubernetes, Node.js, PostgreSQL server, pgvector, Git or compiler.
The user supplies reachable model endpoints and source data. Require full
acceptance on Linux x86-64 with CPython 3.12 and 3.13. Track additional
[platform coverage](release-candidate.md#platform-coverage) separately.

This plan supersedes the [earlier native wheel proposal](../native-pip-package/implementation-plan.md).
The [NVIDIA 1.5.0 integration plan](../nvidia-1.5.0-integration/README.md)
covers upstream changes to storage, conversation memory and packaging.
Use fresh instances. Keep previous releases available to existing operators.
Defer enterprise identity federation, OAuth/MCP authorization and Kumo until
they can run against the new access and deployment model.

## Delivery sequence

| Phase | Depends on | Evidence required before moving on |
| --- | --- | --- |
| 1. Package foundation | Current checkout | Installed CLI, lifecycle tests and baseline contract inventory |
| 2. SQLite storage | 1 | Packaged migrations, catalog and application persistence tests |
| 3. Vector retrieval | 2 | Correct rankings, filters, deletion and reindex recovery |
| 4. FastAPI web surface | 1–3 | Authenticated API, permission tests and reviewed specification differences |
| 5. Static React UI | 4 | Installed application serves the browser workflow without Node.js |
| 6. Configuration and workers | 2–5 | Both interactive and unattended end-to-end runs |
| 7. Distribution | 1–6 | Verified wheel, sdist, source rebuild and test-index installation |
| 8. Cutover | 7 and release checks | Verified public install, transition guide and rollback rehearsal |

Each phase should land with tests for its own behavior. Keep the existing
deployment usable until the replacement passes the release checks. Never
point development migrations or acceptance tests at an operator's catalog.

## Phase 1. Establish the portable package and baseline

1. Use the root [Hatchling project](../../../pyproject.toml) for the
   `py-ontology` distribution. Add `py_ontology` beside the existing
   `auto_ontology` package. Register the `py-ontology` console script. Update
   version lookup, package metadata and lockfile together. Use one version
   for the CLI, browser, API and artifact manifests.
2. Implement the [CLI and Python contracts](architecture.md#start-an-instance)
   over one lifecycle owner. Start Uvicorn in an owned Python process with
   the installed interpreter. Preserve exceptions during context exit.
   Avoid global environment changes in the caller. Pass sensitive settings
   through private process communication and keep them out of arguments.
3. Create the private instance directory and exclusive lock. Use
   `importlib.resources` for packaged migrations, access grants, runtime
   templates, feature flags and static resources. Eliminate dependence on
   repository-relative paths and the caller's current directory.
4. Resolve the Git-only OSSIE and compiler-dependent truststore dependencies
   before testing installation. Keep the current OSSIE revision
   `ba8c7b8eb9be74f46a75c0389f2057f463e7eeb6` and its notices. Verify the
   converter against native YAML, OSSIE YAML and ontology ZIP fixtures.
   Include the Python packages for Fabric in the base dependency set.
5. Preserve the current OpenAPI contracts, role matrix, representative
   streamed responses and [golden catalog reads](../../../auto_ontology/dal/tests/golden).
   Capture expected rows before changing the data layer. Keep an independent
   SQLite Chinook source fixture for the final workflow.

**Acceptance.** Build and install a development wheel outside the checkout.
Check CLI help and version, import the service and test directory creation,
an occupied port, a second instance using the same directory, interrupted
startup and repeated shutdown. The early wheel is a development artifact
until later phases provide the full application.

### Try the development wheel

This build starts a loopback FastAPI server with a private SQLite store.
It serves the React UI, `/api/health/live`, `/api/health` and `/api/version`.
Readiness checks the installed schema revision and returns HTTP 503 on a
mismatch. The package supports SQLite vector retrieval and an
[offline reindex command](#rebuild-local-vectors). You can sign in and
configure an empty instance. Health reports `queryable: true` when at
least one source has a compiled catalog, a compatible index and a ready
chat worker. See [source status and recovery](local-api.md#source-status-and-recovery).

To build from a Git checkout on Linux, use CPython 3.12, Node.js 24.23.0,
pnpm 10.34.3 and `uv` at the repository root. Repeat the first command
after changing frontend sources. The build includes the matching source
archive in both Python distributions.

```bash
python3.12 -m dev_tools.build_ui
uv build
```

To use an existing wheel, start here in the directory containing
`dist/`. The virtual environment needs only Python and pip for installation.

```bash
wheel="$(realpath dist/py_ontology-1.5.1-py3-none-any.whl)"
cd "$(mktemp -d)"
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install "$wheel"
py-ontology --version
py-ontology start --data-dir ./data --port 0
```

In Windows PowerShell, use the same wheel directly.

```powershell
$wheel = (Resolve-Path .\dist\py_ontology-1.5.1-py3-none-any.whl).Path
$work = New-Item -ItemType Directory -Path (Join-Path $env:TEMP (New-Guid))
Set-Location $work.FullName
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install $wheel
.\.venv\Scripts\py-ontology.exe --version
.\.venv\Scripts\py-ontology.exe start --data-dir .\data --port 0
```

On first start, enter the administrator email and type the hidden password
twice. Use at least 12 characters. Open the printed URL to
[sign in and configure models and connections](local-api.md).
Press Ctrl+C to stop the instance and release its
directory lock. Omit `--port` for port 3010. The service creates its data
directory with mode `0700` on POSIX or a restricted, inheritable access
control list on Windows. Use a separate private directory per instance
on a local disk. Let the service create it on NTFS on Windows.

The Python interface owns the same process and stops it on context exit.
The example reopens the directory initialized above. For a new directory,
supply `admin_email` and `admin_password` or set `AUTO_ONTOLOGY_ADMIN_EMAIL`
and `AUTO_ONTOLOGY_ADMIN_PASSWORD` in the environment.

```python
from py_ontology import OntologyService

with OntologyService(data_dir="./data", port=0) as service:
    print(service.url, flush=True)
    service.wait()
```

Use `--config ontology.toml` or `OntologyService(config="ontology.toml")`
for the [configuration examples and model flags](local-api.md#configure-models-at-startup).
Arguments override environment values, which override TOML. Model,
administrator and source settings are validated for structure at startup.
When the required settings are present, the scheduler probes the models
and starts ingestion, including connections saved in Phase 5. SQLite stores
an Argon2id hash of the first administrator's password. Supplying different
credentials on a later start leaves the account unchanged. Model keys and
source passwords supplied at startup stay out of SQLite. Browser saves
encrypt the settings in SQLite using the instance's private `settings.key`.
For [unattended use](architecture.md#python-service), call
`service.wait_until_queryable(timeout=1800)` after starting the service.
It returns when one source is ready. It raises `RuntimeError` for missing
settings or when no source can progress, and `TimeoutError` with the
pending stage if the deadline expires. The listener stays available
for setup while jobs run.

The [wheel test](../../../dev_tools/tests/test_packaging.py) uses the
locked runtime dependencies in a fresh virtual environment. It installs
the wheel with pip, checks dependencies and exercises the installed service
outside the checkout with only the virtual environment on `PATH`.

### Baseline API inventory

At revision `639be559`, compare the [public OpenAPI operations](../../openapi/auto-ontology-api.json)
and [Python operations](../../openapi/backend.json) by HTTP method and path,
normalizing path parameter names. Count operations, not route files. There
are 150 public operations, 110 documented backend operations and 108 shared
pairs. A shared pair can still depend on checks or transformations in Next.js.

| Public operations | Count | Transition |
| --- | ---: | --- |
| Proxied operations with matching backend routes | 105 | Reuse Python handlers and move permission checks, filtering, ownership and response shaping into Python. Review SSO-only routes for deferral. |
| Chat completions, cancellation and watch | 3 | Preserve SSE, caller identity, reconnect behavior and conversation ownership. |
| Configuration | 12 | Implement six read/write pairs against SQLite and preserve scheduler effects. |
| Conversation history and messages | 6 | Use a single persistence layer for chat and browser history. |
| Invitations, auth catch-all and user photo | 8 | Implement local account flows. Inventory actual sign-in, session, profile and admin calls under the two catch-all operations. |
| Custom prompts and acronyms | 9 | Preserve reads, edits and their use in chat. |
| API tokens | 3 | Preserve user-owned token management and revocation. |
| Analytics and health | 2 | Port analytics and adapt the existing Python health route, which is omitted from its OpenAPI file. |
| SSO discovery and providers | 2 | Defer these operations with their UI. |

The last seven rows account for the 42 public operations absent from the
backend specification. Review the two backend-only operations separately.
Keep `POST /api/semantic-compilation/trigger` internal to the scheduler.
Keep `GET /api/sql-attributes` private unless exposed through an explicitly
authorized public contract. The [seven ingestion operations](../../openapi/ingestion.json)
become internal application calls in Phase 6.

## Phase 2. Move application storage to SQLite

1. Extend the [SQLAlchemy schema](../../../auto_ontology/dal/schema.py)
   with local application tables from Prisma. Create an independent SQLite
   Alembic baseline. Update startup, schema inspection, health checks and
   tests to resolve the same packaged revision. Preserve previously applied
   PostgreSQL migration files.
2. Implement the [SQLite storage rules](design-choices.md#sqlite-owns-the-entire-instance)
   in the shared engine and transaction helpers. Set per-connection foreign
   keys and timeouts. Initialize WAL on the local database. Make a verified
   backup before upgrading an existing instance. Fail safely on unsupported
   revisions or an unrelated database.
3. Port catalog and relationship queries first, then semantic edits, search,
   tags, groups, zones, reviews, governed definitions, uploads, profiling
   records and model import/export. Preserve stable text IDs, cascades,
   deterministic ordering and nested transaction behavior.
4. Replace direct application connections in feature flags, the chat and user
   data layers, compilation history and model import locks. Preserve psycopg
   for PostgreSQL **sources**, including profiling and discovery SQL executed
   against a warehouse.
5. Coordinate imports and resets with job claims and persisted scope
   generations. Test stale worker completion, lease recovery and scoped
   deletion. Keep transactions short during concurrent ingestion and chat.

**Acceptance.** Migrate from empty and from a previous SQLite test revision.
Reopen the same files with preserved records. Run the catalog, search and
model round-trip suites on disk. Verify rollback after a failed import,
foreign-key integrity, interrupted upgrade recovery and the absence of a
PostgreSQL connection during application startup and local operations.

### SQLite storage and recovery

Starting the development wheel creates `ontology.sqlite3` in the instance
directory. It uses mode `0600` on POSIX and inherits directory permissions
on Windows. Keep the directory on a writable local filesystem.
Use the same directory to reopen the instance. The service takes its lock
before checking the [packaged SQLite migrations](../../../auto_ontology/dal/migrations_sqlite/versions).
It refuses foreign databases, unknown revisions and incomplete schemas.
Keep warehouse files, including SQLite sources, separate from this file.

Before an upgrade, the service uses the SQLite backup API to capture committed
data, including the write-ahead log. It checks integrity, foreign keys and
the revision in `backups/<revision>-<id>.sqlite3` before changing the live
database. Protect backups like the live database.

To recover after a failed upgrade, stop the instance and keep the original
directory intact, including its SQLite sidecar files. Create a fresh private
directory and copy the verified pre-upgrade backup there as
`ontology.sqlite3`. On POSIX use directory mode `0700` and file mode `0600`.
On Windows, use a fresh directory with the same restricted, inheritable
NTFS permissions as the original. Start the matching previous package
with `--data-dir` pointing at that directory. Check health and retained
records before retiring the original. PostgreSQL migrations and the previous
deployment remain independent.

### Verify Phase 2

Run the following from a checkout with the locked development dependencies.
The local tests use temporary files and reject PostgreSQL connections.

```bash
uv run --locked pytest auto_ontology/dal/tests/local
uv run --locked pytest auto_ontology/dal/tests -k sqlite
uv run --locked pytest dev_tools/tests/test_packaging.py dev_tools/tests/test_service_lifecycle.py
```

The [shared catalog tests](../../../auto_ontology/dal/tests/conftest.py)
exercise SQLite and, when configured, a migrated PostgreSQL test catalog.
Use only a disposable test database for the latter. The local suite also
compares all 122 golden reads, checks native and OSSIE model imports, and
tests interruption, lease expiry, reset and concurrent access across processes.
The existing profiling and discovery queue records a scope generation when
work is submitted. Replacement imports and resets advance it transactionally.
A late worker cannot publish results into the replacement scope.

The [DAL snapshot](../../../auto_ontology/dal/tests/dal_surface.json) adds
the local schema, migration, engine and query helpers, scope invalidation
and an optional `short_wait` argument for upload claims. PostgreSQL callers
retain the original transaction defaults.

## Phase 3. Replace pgvector with local retrieval

1. Extract the store interface used by [retrievers](../../../auto_ontology/utils/retriever.py),
   embedding writers, imports, resets and cleanup. Remove direct construction
   and shutdown dependencies on `PostgresVDB` and its engine.
2. Implement the [five SQLite collections and batched cosine search](design-choices.md#vector-retrieval-without-a-service).
   Cover existing metadata predicates, multi-query results, scoped upserts,
   diffs, placement tracking and deletion. Reject unsupported filters rather
   than widening the search.
3. Persist embedding identity and observed dimensions. Provide an
   administrator action to rebuild affected indexes, show progress, recover
   from interruptions and switch generations only after verification.
4. Remove application dependencies on pgvector and `langchain-postgres`
   after the last runtime consumer has moved.

**Acceptance.** Compare fixed vectors with independently computed cosine
distances and expected top-k IDs. Include ties, empty collections, multiple
sources, cross-user exclusion, zero vectors, two different dimensions and a
model change at the same dimension. Interrupt a rebuild and a reset, restart
and check for stale or missing records. Record latency, memory and file size
for 1,000, 10,000 and 100,000 vectors.

### Rebuild local vectors

Stop the service and run the command as the owner of its existing data
directory. The CLI takes the same exclusive lock as `start`. It reads the
committed catalog and uploaded transcripts from SQLite. A fresh instance
has nothing to index. Reindexing never connects to the source warehouse
or includes private application chat history.

```bash
py-ontology reindex --data-dir ./data --status
py-ontology reindex --data-dir ./data --config ontology.toml
py-ontology reindex --data-dir ./data --config ontology.toml --database chinook
```

Use the [embedding settings](architecture.md#configuration) in the TOML
file, supply `EMBED_ENDPOINT` and `EMBED_MODEL` in the environment or pass
[`--embed-endpoint` and `--embed-model`](local-api.md#change-the-embedding-model).
Use the same model and endpoint when you restart the service.
Include `EMBED_API_KEY` only when the provider requires it. Choose an endpoint
that may receive catalog metadata, semantic definitions and uploaded
transcript text. A rebuild sends query and passage probes, then batches
of documents. `--status` reads saved progress without contacting the endpoint.
It can detect a change of configured model or URL. Only a probe can detect
a change in the length of the vectors returned by that model.

- Omit `--database` to include every source and global definitions. Use an
  existing catalog name to limit the command to one source.
- Progress shows the source, collection, saved row count, expected count,
  state and elapsed time. Press Ctrl+C to interrupt. Rerun the same command
  without `--force` to resume at the last committed batch.
- Unchanged indexes are skipped. A different model, dimension, input
  manifest or source generation invalidates the checkpoint. Use `--force`
  to discard unfinished work and regenerate even unchanged indexes.
- The previous generation remains searchable while compatible. SQLite
  switches all selected replacements together after verifying the expected
  placements. Allow disk space for both generations during a rebuild.

Local model imports invalidate affected indexes in the catalog transaction.
When embedding is requested, a configured endpoint lets the import rebuild
those indexes after commit. A failure returns `reindex_required` and leaves
the imported model in place. An unconfigured instance reports `unavailable`.

### Verify Phase 3

Run the SQLite tests and the installed CLI test from a checkout.

```bash
uv run --locked pytest auto_ontology/dal/tests/local \
  auto_ontology/vdb/tests/test_{profile,runtime,sqlite,vector_contract,shared_vdb}.py
uv run --locked pytest dev_tools/tests/test_{packaging,service_cli}.py
```

The [wheel test](../../../dev_tools/check_wheel.py) uses a keyless loopback
embedding fixture. It stops a running rebuild, resumes from a saved batch,
retrieves a turn after reopening the instance and checks status with the
endpoint stopped. The base installation excludes `pgvector` and
`langchain-postgres`. The existing PostgreSQL deployment selects the
`legacy-postgres` extra. The two analysis modules in the DAL snapshot now
accept the shared [vector store interface](../../../auto_ontology/vdb/base.py).

See the [benchmark results and reproduction steps](vector-benchmark.md)
for latency, memory and disk usage at all three sizes.

## Phase 4. Move web authentication and authorization to FastAPI

1. Implement local administrator bootstrap, password sign-in, logout,
   account management, viewer invitations, profile updates, password reset,
   session expiry and API tokens. Create the first administrator exactly
   once. Forbid public registration and removal of the last administrator.
2. Implement the [access controls](design-choices.md#replace-the-trust-boundary-before-exposing-fastapi).
   Make the [packaged access grants](../../../auto_ontology/server/users/access.json)
   authoritative when retiring the frontend generator. Keep account
   administration bound to the user's own role. Group membership must never
   grant account administration. Resolve identity on every protected call.
   Remove the trusted-header
   shortcut and cross-origin allowances intended for a separate web server.
3. Port each operation in the [baseline inventory](#baseline-api-inventory).
   Cover secondary behavior such as redaction of source credentials,
   responses enriched with author names, configuration-triggered jobs and
   user-scoped conversation lists. Keep SSE responses unbuffered.
4. Replace the Next.js specification generator with the FastAPI public
   contract, retaining permission annotations. Generate it without a live
   database. Compare old and new operations in CI and record a reason for
   each change. Keep private worker controls out of the public schema.

**Acceptance.** Exercise anonymous, viewer and admin requests directly.
Check 401 and 403 responses, forged identity headers, invalid origins,
expired cookies, revoked tokens, last-admin protection, and two users trying
to read, watch or cancel each other's chats. Validate upload bytes, streamed
events, cancellation, history and error payloads. Fail CI on a route with
neither an explicit public declaration nor a permission.

### Verify Phase 4

The [local API guide](local-api.md) covers sign-in, session and API token
use, invitation redemption and source recovery. The
[standalone public contract](../../openapi/py-ontology-api.json) comes from
FastAPI. The [contract check](../../../dev_tools/generate_public_openapi.py)
compares all 150 legacy operations. It requires 145 shared operations to
keep their grants and records why five are retired. Phase 4 added eleven
operations, Phase 5 added three for model settings and Phase 6 added
two for recovery. The two [relationship review operations](local-api.md#review-possible-relationships)
bring the standalone contract to 163 operations.
The previous Next.js and MCP contract remains available for existing deployments.

```bash
python3.12 -m dev_tools.build_ui
uv run --locked python -m dev_tools.generate_public_openapi --check
uv run --locked pytest dev_tools/tests/test_local_web.py \
  dev_tools/tests/test_service_cli.py dev_tools/tests/test_service_lifecycle.py \
  dev_tools/tests/test_packaging.py
uv run --locked pytest auto_ontology/dal/tests/test_model_interchange.py -k 'http and sqlite'
```

The tests use temporary instances, an isolated installed wheel and a
controlled chat worker. They check access before request parsing, permission
changes, single-use links, live cancellation, history isolation and binary
transfers. The worker tests exercise the HTTP and persistence paths without
contacting a model provider.

## Phase 5. Compile and serve the existing UI

1. Move page routing and shared layout into a Vite browser entry point with
   React Router. Reuse the existing visual components and API client.
   Replace Next.js links, images, dynamic imports, route parameters, server
   reads and Better Auth calls. Preserve themes, breadcrumbs and deep links.
2. Fetch the session, permissions, feature flags and application version from
   FastAPI. Provide login, setup, model settings, connections, user and group
   administration, catalog, exploration, term editing, search and chat.
   Hide deferred integrations and clear user-specific caches on sign-out.
3. Add source forms for SQLite and DuckDB and validate every supported
   connector's structured inputs. Provide test and save actions for models,
   source credentials and ingestion scope. Show setup, compilation,
   reindexing, error and retry states separately.
4. Serve the compiled output with FastAPI. Keep runtime configuration out
   of compiled JavaScript. Load all fonts, icons and application code from
   the installed package.

**Acceptance.** Use a real browser against the installed wheel with Node
removed from the runtime PATH. Exercise login, logout, direct navigation,
reload, viewer restrictions, a graph view, semantic edits, search and chat.
Check asset types and caching, API 404s, inaccessible source archives and
absence of calls to a Next.js server or development asset host.

### Verify Phase 5

The [builder](../../../dev_tools/build_ui.py) creates a normalized source
tarball from tracked inputs and runs Vite in a fresh extraction. The build
hook checks that the source, version and compiled resources still match.
Follow the [development wheel quickstart](#try-the-development-wheel)
through installation. Back at the repository root, use the absolute path
of that virtual environment's Python executable for the browser check.

```bash
python3.12 -m dev_tools.build_ui --compare --offline
uv run --locked pytest dev_tools/tests/test_setup_models.py \
  dev_tools/tests/test_setup_sources.py dev_tools/tests/test_local_web.py \
  dev_tools/tests/test_packaging.py
cd frontend
pnpm install --frozen-lockfile --ignore-scripts
pnpm exec playwright install chromium
node scripts/check-standalone.mjs /absolute/path/to/.venv/bin/python
```

The comparison rebuilds from the same inputs using the populated pnpm
cache. For a separate rebuild, unpack `py_ontology/sources/frontend-1.5.1.tar.gz`
and follow [the included instructions](../../../frontend/standalone/REBUILD.md).
The adjacent `manifest.json` records the build revision, tool versions and
SHA-256 hashes. FastAPI serves assets and known browser routes only.

The [Chromium check](../../../frontend/scripts/check-standalone.mjs)
starts an isolated, seeded instance with only its virtual environment on
the service's PATH. It uses a loopback model fixture and a temporary
Chinook SQLite file. It checks a saved glossary edit, graph, search, catalog
and chat before setup finishes. After saving the last model it verifies
sign-out across tabs, invitation redemption, viewer restrictions and a
live answer in the browser. The existing Next.js build remains available
separately.

## Phase 6. Connect configuration, ingestion and chat

1. Reuse the [configuration precedence and first-run flow](architecture.md#configuration),
   encrypted settings, admin model probes and connection test and save
   routes delivered in Phase 5. Add an administrator-only
   `POST /api/semantic-compilation/reindex` for a background rebuild.
   Extend the authenticated
   compilation status with per-source readiness and blocking stages, keeping
   credentials and provider diagnostics out of viewer responses. Reject
   invalid changes without disrupting working
   connections. Keep secrets out of responses, process arguments and logs.
2. Replace import-time settings in the model clients with validated,
   revision-aware configuration. Support authenticated and keyless providers.
   Test structured responses and tool calls. Ensure keyless semantic
   embedding runs and disabled reranking emits no requests.
3. Reuse the [ingestion schedulers](../../../auto_ontology/ingestion_service/__main__.py)
   in the FastAPI lifespan. Replace the [HTTP proxy](../../../auto_ontology/server/ingestion/proxy.py)
   with local calls for ingest, delete, compilation, reset, status, stop and
   conversation graph builds. Keep blocking work off the event loop.
4. After successful setup, ingest configured sources and compile after the
   catalog is available. Preserve an explicit administrator pause. Avoid
   duplicate scheduler starts. Retain isolated chat subprocesses and
   invalidate stale worker settings when models or sources change.
5. Exercise every registry entry through configuration, connection testing,
   schema discovery and read-only execution. Cover PostgreSQL, MySQL, Oracle,
   Databricks, Snowflake, ClickHouse, Trino, BigQuery, Apache Kyuubi,
   HeavyDB, Microsoft Fabric, DuckDB and SQLite. Test PostgreSQL URL aliases
   as one connector. Report missing vendor drivers only on affected sources.

**Acceptance.** Start once with an empty setup and once from Python with
complete settings. Test invalid endpoints, bad credentials, source timeouts,
configuration changes, paused compilation, retry, simultaneous reads and
writes, process termination and clean restart. Demonstrate that the local
workflow needs only the public listener and the configured endpoints.

### Verify Phase 6

After [building the UI](#try-the-development-wheel), run the installed
wheel checks and the [Chromium workflow](#verify-phase-5).

```bash
uv run --locked pytest dev_tools/tests/test_packaging.py dev_tools/tests/test_local_jobs.py \
  dev_tools/tests/test_setup_models.py dev_tools/tests/test_setup_sources.py \
  dev_tools/tests/test_worker_sources.py auto_ontology/server/chat/tests
```

The [installed worker check](../../../dev_tools/check_workers.py) runs in
isolated Python mode outside the checkout. A deterministic loopback provider
accepts keyless structured responses, tool calls and embedding requests.
The actual ingestion, compilation, retrieval, SQL execution and chat
processes use the installed package. The check expects 11 Chinook tables,
3,503 tracks and an invoice total of 2,328.60. It verifies a saved pause,
automatic pickup, online reindexing, conversation persistence after restart,
an unchanged source file and a fully configured start with one missing file
alongside the working source.

Registry tests exercise remote dispatch with driver doubles. Live warehouse
coverage depends on the integration fixtures and access to those services.
The model fixture checks the protocol and execution path. It does not
measure answer quality on an external model.

## Phase 7. Build and verify the distribution

Follow the [release candidate guide](release-candidate.md) to build and audit
the artifacts, run the installation matrix and stage the verified files on
TestPyPI. Record the results for each candidate before proceeding to Phase 8.

Build from a clean release revision. Use the pinned package manager, a
frozen frontend lockfile and the Python build backend. Produce both
`py_ontology-<version>-py3-none-any.whl` and
`py_ontology-<version>.tar.gz`. The Python sdist and the nested UI source
tarball serve different purposes. Ship the following tree in both artifacts.

```text
auto_ontology/                         Python implementation and resources
└── dal/migrations_sqlite/            SQLite migration environment and revisions
py_ontology/
├── __init__.py
├── cli.py
├── service.py
├── static/
│   ├── index.html
│   └── assets/                       Compiled JS, CSS, fonts and images
└── sources/
    ├── frontend-<version>.tar.gz     Rebuildable UI source
    └── manifest.json                 Version, revision, tool versions and SHA-256 hashes
```

1. Stage the tracked UI source, referenced shared inputs, public assets,
   source licenses, notices, package manifest, lockfile, build configuration
   and rebuild instructions. Include generated inputs needed to rebuild
   without the parent checkout. Exclude secrets, private registry credentials,
   local data, caches, build output, source maps containing secrets and
   `node_modules`. Reject links escaping the staged tree.
2. Archive in stable path order with normalized ownership and timestamps.
   Build the production UI from that snapshot. Verify all referenced chunks
   exist. Include matching checksums and third-party notices. Fail packaging
   if the version, source archive or browser assets are missing or stale.
3. Include compiled assets as package data. Build the wheel again from the
   Python sdist with no Node.js, Git or frontend build step. Compare the
   packaged UI and source hashes. Separately unpack the UI archive on a
   build machine and reproduce the browser build with the pinned toolchain.
4. Inspect dependency metadata for Git URLs, local paths, private indexes
   and undeclared resources. Run `twine check --strict`, inspect both
   archives and enforce the applicable [PyPI upload limits](https://docs.pypi.org/project-management/storage-limits/).
   Test each artifact with fresh virtual environments outside the checkout.
   Run `python -m pip check` and the acceptance workflow on each install.
5. Check control of the requested name on both indexes. A missing project
   page cannot establish availability under [PyPI naming rules](https://docs.pypi.org/project-management/choosing-a-name/).
   Use protected release jobs and [Trusted Publishing](https://docs.pypi.org/trusted-publishers/).
   Verify the exact candidate from TestPyPI using production PyPI for its
   dependencies. Record the artifact hashes before authorizing production.

**Acceptance.** Complete the required checks below with the staged candidate.
Verify that installing and starting the application neither compiles the UI
nor downloads additional application assets. Browser rebuilds are a separate
build-machine check.

## Release checks

Run the same installation, service, worker and browser tests on Linux
x86-64, macOS and native Windows with both supported Python versions.
Linux checks gate TestPyPI staging. macOS and Windows checks are advisory.
WSL 2 testing is optional.

Use deterministic model fixtures for CI and a separate configured live-model
run for release evidence. Do not put provider secrets or customer data in
fixtures. Record which connector checks used a live service and which used
a driver test double.

| Check | Evidence |
| --- | --- |
| Clean installation | Wheel and sdist install in new venvs without the checkout, Node, Git, a compiler, a container engine or an internal database service. |
| First run | First admin is created securely. Setup remains reachable without models or sources. Restart preserves the password. |
| Unattended run | The Python context manager starts, waits for query readiness and shuts down cleanly. A timeout identifies the blocking stage. |
| Chinook | Ingest all 11 user tables from the [SQLite fixture](../../../dev_tools/fixtures/sql/chinook.sql). Compare answers, generated SQL and returned rows with the direct queries below. |
| Semantic management | Edit a term, relationship and SQL attribute. Verify readback, re-embedding, search, native YAML export/import and persistence after restart. |
| Authentication | Admin and viewer permissions differ as expected. Unauthorized direct API calls fail. Cross-user history and streams remain private. |
| Source isolation | Source files remain unchanged. The internal database and backups cannot be registered as sources. All 13 connector contract suites run. |
| Worker failure | Simulate a failed ingest, interrupted compilation and cancelled chat. Show useful errors, release locks, retry safely and avoid duplicate rows. |
| Embeddings | Probe different dimensions, change models, interrupt reindexing and verify recovery without mixed results. |
| State recovery | Upgrade and restore a populated SQLite instance, then recreate the venv and reopen the same data directory. |
| Process lifecycle | Fail a port collision cleanly. Stop twice, interrupt with Ctrl+C and verify no listener, worker or lock remains. |
| Artifact audit | Both Python artifacts contain identical compiled UI files, a matching rebuildable UI archive, migrations, permissions, licenses and notices. |

Build the SQLite fixture with the existing
[fixture builder](../../../dev_tools/fixtures/build_sqlite_fixtures.py).
Use a separate temporary directory for the application database. The
following reference results are for the repository's Chinook fixture.

```sql
SELECT COUNT(*) FROM Track;
-- 3503

SELECT ROUND(SUM(Total), 2) FROM Invoice;
-- 2328.60

SELECT ar.Name, COUNT(*) AS tracks
FROM Track AS t
JOIN Album AS al ON al.AlbumId = t.AlbumId
JOIN Artist AS ar ON ar.ArtistId = al.ArtistId
GROUP BY ar.ArtistId, ar.Name
ORDER BY tracks DESC, ar.Name
LIMIT 1;
-- Iron Maiden, 213
```

## Phase 8. Publish and retire the previous deployment

1. Publish the verified artifacts under `py-ontology` through the protected
   production release job. Verify hashes and repeat a clean
   `python -m pip install py-ontology` and startup from the public index.
   Stop the cutover if installation, account protection, data integrity or
   the end-to-end checks fail.
2. For operators who want to transfer definitions, export native model YAML
   from the old deployment. Keep the old database and deployment intact.
   Start a **fresh** instance, recreate accounts and settings, connect the
   same sources and ingest their catalog. Import supported definitions,
   inspect conflicts, rebuild embeddings and compare representative terms,
   relationships, SQL attributes and answers. Users, passwords, tokens,
   settings, job history and conversations do not migrate through model YAML.
3. Make pip the supported install in the README, deployment and development
   guides. Update architecture, authentication, connection docs, generated
   API references and relevant skills. Follow the [skill publication rules](../../../AGENTS.md)
   for later skill edits. Keep release evidence and known limitations with
   the version being shipped.
4. Retire the superseded Compose, Helm, image release and migration jobs,
   Next.js runtime, Prisma and application PostgreSQL paths. Replace CI jobs
   with Python, static UI, OpenAPI, clean-install and browser tests. Keep
   PostgreSQL source integration coverage. Do not uninstall earlier releases
   or remove operator data, volumes or backups.

**Rollback.** Before cutover, a failed check leaves the existing deployment
in place. After cutover, stop the new instance and return to the preserved
release and its original data if necessary. Changes made in the new instance
are separate. Preserve them before rollback. For later SQLite upgrades,
restore the matching pre-upgrade backup and key with the previous wheel.
Verify sign-in, catalog reads, history and a reference query before declaring
recovery complete.
