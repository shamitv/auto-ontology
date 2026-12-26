<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Py-Ontology design choices

*Proposed · [Architecture](architecture.md) · [Implementation plan](implementation-plan.md)*

The release must pass a clean installation test on a machine with Python,
pip and a browser. Everything needed to operate the application comes from
the Python installation. The administrator supplies access to models and
source data. A driver required by a particular source affects only that
connection.

## One web application

Keep the existing React components, TypeScript, Tailwind styles, graph
views, query cache and [request wrapper](../../../frontend/api/requests.ts).
Build a static single-page application with Vite and React Router. Replace
Next.js navigation, server-rendered layouts, redirects, session hydration
and server-only data fetching. Resolve the signed-in user, effective
permissions, feature flags and version from the same FastAPI origin.

The [current layout](../../../frontend/app/layout.tsx) reads cookies and
settings while rendering. The [route handlers](../../../frontend/app/api)
also provide authentication, database operations and response filtering.
Copying a static export would lose these behaviors. Bundling a standalone
Next.js server would retain Node.js and a second process responsible for
access control. Moving these responsibilities to Python makes the compiled
UI a platform-independent package resource.

Register API routes before the asset handler. Serve versioned assets with
immutable caching and revalidate the HTML entry point. Fall back to the
entry point only for browser navigation to supported routes. Missing assets
and unknown API paths keep their proper HTTP errors. A refresh on a deep
link such as `/settings/connections` must work without a development server.
Keep source archives, configuration, backups and raw uploads outside the
web root.

### Replace the trust boundary before exposing FastAPI

The existing [identity helper](../../../auto_ontology/server/identity.py)
accepts a user ID from a trusted gateway. The packaged server receives
untrusted browser requests directly. Remove that trust path before serving
protected operations. Resolve a principal from the session or a valid local
API token and pass it through FastAPI dependencies to service and storage
operations. Never use a caller-supplied identity header to authorize or
attribute work.

- Port the [role matrix](../../../auto_ontology/server/users/access.json) and the
  operation permissions in the [public contract](../../openapi/auto-ontology-api.json).
  Require an explicit permission or an explicit public designation on each
  operation. Deny unmapped requests. Keep admin, viewer and last-admin rules.
- Store Argon2id password hashes. Issue opaque, revocable session tokens,
  store their digests in SQLite and use HttpOnly, SameSite cookies. Use
  Secure cookies on HTTPS. Validate the host and origin, protect state
  changes with CSRF tokens and throttle sign-in. Invalidate sessions on
  logout, account disablement and password reset. Follow the
  [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
- Require a valid session for account management. Preserve local API token
  ownership, expiration and revocation. Never give a token more permissions
  than its current owner. Public operations are limited to authentication
  entry points, single-use invitation redemption and minimal health probes.
- Enforce object ownership for history, messages, streaming, reattachment
  and cancellation. Retain per-user filtering, secret removal, byte-preserving
  uploads and exports, and private response caching rules formerly applied
  by the gateway. UI visibility alone cannot enforce a permission.
- Defer SSO, delegated source identity, OAuth and MCP authorization in the
  first local release. Hide those controls and omit those operations from
  the advertised API. Never turn a federated connection into a shared
  credential connection implicitly.

## SQLite owns the entire instance

Use the standard Python SQLite driver, SQLAlchemy Core and one new Alembic
history. A fresh database allows the application to replace three PostgreSQL
namespaces without replaying PostgreSQL-specific migrations or requiring the
Prisma CLI. Preserve the existing Postgres migration history unchanged for
old releases.

| Current owner | Target representation |
| --- | --- |
| [Catalog and semantics](../../../auto_ontology/dal/schema.py) | Retain stable text identifiers, relationship tables, constraints, imported IDs, review history and cascading deletes. Generate UUIDs in Python. |
| [Prisma schema](../../../frontend/prisma/schema.prisma) | Move local accounts, sessions, API tokens, invitations, prompts, acronyms, configuration, chat messages, conversations and analytics into the same metadata and migrations. Prefix application tables where names collide with transcript tables. |
| [Vector collections](../../../auto_ontology/vdb/__init__.py) | Store vectors and metadata by collection, source and existing placement ID. Keep indexes for frequently used metadata filters. |
| [Background jobs](../../../auto_ontology/ingestion_service/profiling_jobs.py) | Keep job state, progress, leases, cancellation and failure details in SQLite. Claim work with atomic conditional updates. |

### SQL portability

| PostgreSQL dependency | SQLite implementation and checks |
| --- | --- |
| JSONB, arrays and array operators | Use JSON for structured values and ordered lists, association tables for relational membership and indexed lookup. Test nulls, empty lists, duplicates and ordering. |
| PostgreSQL inserts, casts, aggregates and `ANY` | Use SQLite conflict handling, SQLAlchemy expanding parameters and explicit ordering. Batch within the connected SQLite bind limit. Preserve savepoints and atomic imports. |
| Time, UUID and sequence defaults | Store UTC timestamps consistently and generate text IDs in Python. Use SQLite integer primary keys where the current history tables require generated integers. |
| Trigram indexes and case-insensitive operators | Implement normalized substring matching and exact synonym tokens. Preserve field boundaries, escaping, ordering and pagination from [global search](../../../auto_ontology/dal/search.py). |
| PostgreSQL schemas and raw psycopg calls | Route application reads and writes through the common store, including user lookups, groups, feature flags, analytics, chat persistence and compilation history. Keep source-specific drivers and SQL in the source connectors. |
| Advisory locks and row locks | Use an exclusive process lock per instance, coordinated scope resets and version-checked writes. Test the [reset and upload interaction](../../../auto_ontology/dal/scope_lock.py) across process boundaries. |

### Concurrency and recovery

Use WAL, foreign keys on every connection, a bounded busy timeout and short
write transactions. [SQLite WAL](https://sqlite.org/wal.html) allows
concurrent readers and one writer. Run a single Uvicorn worker with one
scheduler owner. Limit concurrent write batches. No write transaction may
span an LLM request, warehouse query or a streamed response.

Keep the current [transaction and savepoint semantics](../../../auto_ontology/dal/session.py).
Serialize resets and imports in the owning application process. Increment
a persisted scope generation on reset. Background work records its generation
before external calls and checks it inside the final write transaction.
Discard stale results. Delete scoped rows and vectors atomically so a delayed
worker cannot recreate a reset scope.

Acquire the instance lock before checking schema versions. Back up a populated
database with SQLite's online backup API before applying an upgrade. Verify
the backup and migration head before starting workers. Reject newer schemas,
unrecognized files and failed migrations with recovery instructions. Never
replace a failed database with an empty one. Restore into a stopped instance
with the matching key and package version. Test rollback with committed data
still in the WAL.

## Vector retrieval without a service

Preserve the behavior of the [current vector store](../../../auto_ontology/vdb/postgres.py)
behind a Python interface. Use the existing five collection identifiers for
catalog objects, semantic definitions, conversation turns, conversation
nodes and one-hop paths. Retain per-source and per-conversation deletion,
content diffs, incremental upserts, metadata filters and placement identity.

1. Probe the configured embedding endpoint. Reject empty, nonfinite,
   zero-norm or inconsistently sized vectors. Record the observed length,
   model identifier, endpoint and query/document prefix policy. Exclude
   secrets from the model identity.
2. Store normalized little-endian float32 vectors as BLOBs. Keep text,
   filterable fields and additional metadata alongside each vector. Enforce
   the expected byte length on reads and writes.
3. Apply scope and metadata filters before scoring. Scan matching vectors in
   bounded batches. Compute cosine distance as `1 - dot(query, vector)` with
   normalized vectors, retaining the best k candidates across batches. Break
   ties by stable row ID. Preserve the existing `text`, `metadata` and
   `_distance` result shape and lower-is-better thresholds.
4. When the model identity or dimension changes, mark affected indexes stale
   and request explicit reindexing. Build a replacement generation, verify
   coverage and activate it transactionally. A failed rebuild is resumable.
   Never mix embeddings from different models, even at the same dimension.

Exact search trades index maintenance for linear work per filtered query.
At 2,048 dimensions, 100,000 vectors take about 781 MiB before metadata and
SQLite overhead. Measure candidate count, latency, peak memory and database
size on representative catalogs. Consider an optional approximate index only
after measuring a workload that needs it.

## Configuration and source access

Replace import-time model constants and process-wide connector caches with
instance settings and a configuration revision. Resolve the same revision
for ingestion and questioning. Test changes before committing them. Drain
workers using superseded settings and start replacements with the new
revision. Keep the existing configuration active on failure.

Store UI-managed credentials using authenticated encryption with a randomly
generated instance key held in an owner-readable file outside SQLite. Keep
supplied environment secrets transient. A missing or incorrect key requires
restoration or explicit credential re-entry. Do not silently regenerate a key
for existing ciphertext. A copy of the database alone should not reveal
credentials. Anyone with access to both the key and database can decrypt
them. Protect backups accordingly. Catalog samples, prompts and chat history
remain sensitive even when connection secrets are encrypted.

Keep all 13 [source connectors](../../connections.md) in the base install.
Load vendor libraries on demand. Test an unavailable driver independently of
other sources. Microsoft Fabric still requires its Microsoft ODBC driver
when selected. No system driver is required to start or use a SQLite source.
Keep local files read-only, disable access to unrelated files from generated
queries and prevent local sources from referring to the application's own
files. Retain PostgreSQL-specific profiling for PostgreSQL sources.

## Distribution and compatibility

Use the existing [Hatchling build](../../../pyproject.toml) and ship one
platform-independent application wheel. Pip selects compatible native Python
dependencies for the target, including `pywin32` only on Windows. Keep
platform-specific file locks, access controls, socket transfer and console
signals behind the same CLI and Python interface. Run the full installation,
service, worker and browser suite against the same wheel and sdist on Linux
x86-64, macOS and native Windows. See the
[platform coverage table](release-candidate.md#platform-coverage).

- **UI provenance.** Build the browser assets from the exact source snapshot
  in the UI tarball. Include a pinned lockfile, build instructions, licenses
  and hashes. Both the wheel and Python sdist carry the browser assets and
  the compressed source archive. Rebuilding the Python wheel from the sdist
  uses those assets. Node.js and pnpm are release tools only.
- **Index dependencies.** PyPI rejects [direct URL dependencies](https://setuptools.pypa.io/en/latest/userguide/dependency_management.html#direct-url-dependencies).
  Vendor the currently pinned OSSIE converter under a private import path
  with its upstream revision, license and notices. Replace `pyjks` and its
  compiled `twofish` dependency with [purejks](https://pypi.org/project/purejks/)
  after truststore compatibility tests. Keep optional private-index features
  such as Kumo outside the public base dependency graph.
- **Fresh instances.** Do not convert existing PostgreSQL installations in
  place. Use the [model document](../../../auto_ontology/server/model_interchange/schemas.py)
  for supported semantic definitions. It does not transfer the entire
  application database. Leave existing installations and data intact.

The [release procedure](implementation-plan.md#phase-7-build-and-verify-the-distribution)
covers installation tests, artifact checks and the conditions for retiring
the existing infrastructure.
