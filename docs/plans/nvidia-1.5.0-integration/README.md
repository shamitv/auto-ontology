<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Integrate NVIDIA Auto-Ontology 1.5.0 into py-ontology

**Status — review complete, implementation proposed.** The
[baseline and results](results.md) record the two revisions, ten conflicting
files and failures reproduced before integration.

Bring the [eight upstream commits](https://github.com/NVIDIA/auto-ontology/compare/48dd4938aacaa8d8a80b87399cb5247abed94058...a8bc7ccff4cf03ab056126cd8ff90d9781a3b659)
into the package branch. An existing user must be able to upgrade, reopen
their SQLite instance, manage uploads and ask questions with the same
permissions, reviewed relationships and SQL safeguards. The wheel must
still run without PostgreSQL, pgvector, Node.js or a container. Keep the
server deployment and its PostgreSQL upgrade path working too.

## Delivery sequence

Use a separate integration branch containing the current `feat/pypi-package`
history. Merge the pinned NVIDIA commits in ancestry order. Each row starts
from the previous verified revision. Record the resulting commit and test
evidence in [results.md](results.md) before moving on.

| Phase | Incoming revision | Evidence required to proceed |
| --- | --- | --- |
| 0. Establish the control | Local baseline | Reproducible upgrade fixtures and a working control wheel |
| 1. Connector, MCP and UI | Through `c40efc17` | Exact integers, working API routing and scoped navigation |
| 2. Vector storage | `49bbd8ea` | Width mismatch, cleanup and reindex recovery tests on both stores |
| 3. Uploads and schema | `8bb47f29` with memory off | One PostgreSQL head, SQLite upgrades and working uploads |
| 4. Conversation memory | Same change, after phase 3 | Owner isolation, protected answers, deletion and worker recovery |
| 5. Version and packaging | `a8bc7ccf`, including `b6b3f549` | Both histories present, matching versions and passing installed-package checks |

The target is a tested local integration branch. Publishing packages,
deploying images and changing an operator's instance are separate decisions.

## Phase 0. Establish the control

1. Record the starting commit and check that it descends from `91e5dab7`.
   Compare it with the [reviewed NVIDIA tip](https://github.com/NVIDIA/auto-ontology/commit/a8bc7ccff4cf03ab056126cd8ff90d9781a3b659).
   Recalculate the incoming commits, conflicts and migration heads if either
   side has moved. The 234 older upstream commits already have local ancestry.
2. Build the control from a clean revision using the
   [package verification guide](../py-ontology/release-candidate.md).
   In a disposable instance, create two users and two databases. Save
   transcripts with the same filename in both databases, reviewed links,
   a dictionary edit, a profile and a known search hit. Record expected
   owners, row counts, query results and permissions. Stop the instance and
   preserve an untouched copy for each upgrade and rollback test.
3. Prepare separate disposable PostgreSQL catalogs at each of the two
   pre-integration heads and an empty database. Keep fixture credentials,
   model inputs, data files and generated artifacts outside Git.

## Phase 1. Integrate the four changes through `c40efc17`

- **Semantic Input** — adopt the Supplements label. Verify that creating
  and editing an existing definition retains its stored value.
- **Exploration** — carry the database scope from the mini-map into the
  destination graph, or load the requested node explicitly. Test a table
  outside the first 500 global nodes, a view, a column and a term. Follow
  the link, reload and check that the intended object remains selected.
- **Snowflake** — exercise a nullable scale-zero column with
  `9007199254740993`, its negative and NULL. Compare the connector, JSON,
  [chat table](../../../frontend/lib/parseSqlResponse.ts) and CSV output.
  Preserve integer digits through parsing and export without changing
  ordinary decimal values. Use synthetic rows for the regression test.
- **MCP** — test `AUTO_ONTOLOGY_API_INTERNAL_URL` set and unset. Verify
  server-side calls use the configured address, public sign-in URLs still
  work and client errors omit the internal host. Keep MCP separately
  installable and preserve the standalone package's authentication model.

## Phase 2. Make changing vector width recoverable

1. Retain [shared row helpers](../../../auto_ontology/vdb/base.py) and
   [SQLite model probing](../../../auto_ontology/vdb/profile.py). Apply
   `EMBED_DIMENSIONS` and Helm's `embedDimensions` to PostgreSQL. Test the
   2048 default, an explicit size, and invalid values outside 1–4000.
2. Check the stored and requested widths before reads and writes, including
   the owner-scoped search introduced in phase 3. A mismatch must give an
   actionable error. A valid search with zero matches must remain distinct.
3. Make scoped cleanup independent of embedding width. Test two databases
   in one collection with a changed width. Reset one and verify its rows
   and vectors disappear while the other database's records remain intact.
   Cover [post-commit cleanup](../../../auto_ontology/dal/reset.py) failures
   and retry. Rebuild a fresh index and demonstrate recovery after interruption
   using the [local reindex procedure](../py-ontology/implementation-plan.md#rebuild-local-vectors).

## Phase 3. Upgrade both schemas and preserve existing uploads

Merge the chat-memory change as a unit. Keep `app_conversation_enabled`
and `conversation_enabled` off by default. Disabling recall alone leaves
the upload schema and memory population paths in use.

| Store | Implementation | Upgrade proof |
| --- | --- | --- |
| PostgreSQL | Generate an Alembic merge revision with parents `65b67e67d05e` and `9551aa9edbb4`. Pin `backend.alembicRevision` in [Helm](../../../helm/auto-ontology/values.yaml) to the new head. Leave applied revisions intact. | Upgrade from empty and from each parent. Require one head, a clean `alembic check`, startup readiness and preserved profiling and conversation records. |
| SQLite | Add a [packaged migration](../../../auto_ontology/dal/migrations_sqlite/versions/) after `local_009_provenance`. Backfill `origin` as `upload`, constrain it to `upload` or `app` and allow a null `source_version`. | Compare fresh and upgraded schemas with [catalog metadata](../../../auto_ontology/dal/local_schema.py). Preserve IDs, owners, statuses, approvals and history. Exercise the [backup and restore path](../../../py_ontology/_storage.py). |

Keep SQLite transactions and busy handling in the upload DAL. Restrict
PostgreSQL's `set_config` lock timeout to that dialect. Test create, list,
replace, rebuild and delete with both flags off. Race replacement with a
delete and a stale worker. Verify the newest accepted version survives.
When the same filename exists in several scopes, let the owner choose a
database or replace a specific row. Verify a second owner cannot replace it.

## Phase 4. Protect the boundary between chat history and memory

1. **Identity and scope.** Consolidate the duplicate `AgentRequest.user_id`
   in [state.py](../../../auto_ontology/retrieval/text_to_sql/state.py).
   Derive the owner from the authenticated caller. Test a missing identity,
   explicit and inferred databases, and two users with identical conversation
   names. Filter by owner and database before ranking. Implement
   `retrieval_within` in the [store interface](../../../auto_ontology/vdb/base.py)
   and [SQLite store](../../../auto_ontology/vdb/sqlite.py). A nearer match
   owned by someone else must neither leak nor hide the caller's match.
2. **Protected results.** Apply the [governed-answer policy](../../../auto_ontology/retrieval/text_to_sql/follow_up.py)
   before embedding, summarizing or indexing app chats. Use a verified
   calculation containing a distinctive value and SQL. Inspect model inputs,
   stored text, graph and recall results. Withdraw the rule, change access
   and repeat the question. Require fresh authorization and execution or
   refusal. Preserve SQL review, correction limits and the no-budget refusal.
3. **Runtime differences.** Read local messages from `app_message` and
   `app_conversation` through the package DAL. Use the frontend schema only
   on the server. Keep the profiling dispatcher, a single graph scheduler
   and the ingestion completion callback. Integrate local work with the
   [existing worker](../../../py_ontology/_worker.py). Exercise restart,
   cancellation, duplicate triggers, a newer answer during processing and
   removal after the source chat is deleted.
4. **Opt-in behavior.** Exercise all four combinations of the two flags
   against both stores. Verify the 30-minute idle boundary, population
   without recall, recall of eligible existing uploads without new app
   ingestion, and cleanup when population is off. Keep the defaults off.

## Phase 5. Reconcile versions and verify the installed application

Keep the `py-ontology` distribution, CLI, package data, SQLite migrations
and optional server dependencies. Coordinate the root and frontend versions
in the same change. The [UI builder](../../../dev_tools/build_ui.py) rejects
a mismatch and reads tracked frontend files. Regenerate `uv.lock` with
`uv lock` after reconciling metadata. Keep MCP's own lockfile consistent.
Regenerate public, internal, frontend and MCP API descriptions and review
permission changes. Check that Helm points to builds containing the merged
code and schema.

| Verification | Evidence to record |
| --- | --- |
| Ancestry | Both the starting package commit and `a8bc7ccf` pass `git merge-base --is-ancestor <revision> HEAD`. No unresolved paths or unintended changes to package resources. |
| Backend and workers | Follow [Python CI](../../../.github/workflows/ci-python.yml) with the Kumo and legacy PostgreSQL extras and disposable fixtures. Run the complete `auto_ontology` and `dev_tools` suites. Record failures and skip reasons. Only live Databricks, Fabric and MySQL tests may skip. |
| API and MCP | Run [API drift checks](../../../.github/workflows/ci-openapi.yml) including `dev_tools.generate_public_openapi --check` and the [MCP suite](../../../.github/workflows/ci-mcp.yml). Verify the bundled and public MCP descriptions match. |
| Browser | Run [frontend CI](../../../.github/workflows/ci-client.yml), `pnpm exec vitest run` and `pnpm build:standalone`. Test navigation, uploads, settings and permissions in the installed UI. |
| Distribution | From a clean candidate commit, follow [wheel and sdist verification](../py-ontology/release-candidate.md#build-from-a-clean-commit) through local installation and Chromium checks on Python 3.12 and 3.13. Check matching CLI, API, UI and artifact versions. |
| Local behavior | Replay the control cases after upgrade and restart. Verify [reviewed relationships and chat](../chat-query-accuracy/README.md#verification), [documentation and exports](../database-documentation/README.md#verification-and-proposed-release-gates) and [governed SQL](../full-table-profiling/implementation-plan.md#phase-6a-semantic-integration-and-sql-enforcement). Report any live-model checks separately from deterministic tests. |

## Rollback

Stop at the last verified phase if a check fails. Keep the source branch
and control artifacts available. For a memory incident, disable both flags,
stop writers and remove affected derived records before rebuilding from
eligible turns. Disabling a flag does not erase stored data.

For a schema or index failure, stop the candidate and restore the matching
pre-upgrade backup to a separate location. Start the previous build with
its original embedding model and width. Repeat the control reads, ownership
checks and a known query before switching back. Retain the failed instance
for diagnosis and account for any writes since the backup.
