<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Implement the native pip package

*Proposed implementation*

## 1. Build the wheel and runtime assets

1. Extend the root Hatchling build. In a clean x86-64 WSL build environment,
   run the existing pinned frontend build with `NEXT_OUTPUT=standalone`.
   Locate the traced application's `server.js` and copy `public` and
   `.next/static` next to it using the layout established by the Dockerfile.
   [Frontend build and runtime layout](../../../frontend/Dockerfile)
2. Stage the standalone UI, its traced modules, Prisma CLI and schema,
   Alembic configuration and revisions, and license notices as build data.
   Store the Node payload as an archive to preserve internal symlinks.
   Check that those links stay within the staged payload and package only
   the staged release files. Tag the wheel `py3-none-linux_x86_64` with
   `Requires-Python: >=3.12,<3.14`. [Hatch wheel builder](https://hatch.pypa.io/dev/plugins/builder/wheel/)
3. Extract the Node payload into a versioned directory under the instance
   state directory. Reuse it on restart and check that the archive contains
   the expected entry points before extraction. Make both Alembic migration
   execution and the backend's schema-head check resolve packaged resources
   while preserving their existing checkout and container paths.

## 2. Add the Python service API

Export `AutoOntologyService` and `ModelEndpoint` from
`auto_ontology.service`. Expose `migrate()`, `start()`, `stop()`,
`wait_until_queryable(timeout=...)`, and the context manager. Use a separate
`ModelEndpoint` for `non_reasoning` when supplied. Accept an optional API key
per endpoint. Default the UI, backend, and ingestion ports to 3010, 3011,
and 3012, with all three processes bound to loopback.

```python
import os

from auto_ontology.service import AutoOntologyService, ModelEndpoint

service = AutoOntologyService(
    source_database_url=os.environ["CHINOOK_SOURCE_URL"],
    catalog_database_url=os.environ["AUTO_ONTOLOGY_CATALOG_URL"],
    reasoning=ModelEndpoint(
        os.environ["INKLING_BASE_URL"], "Inkling-2-Mini-UD-Q4_K_M"
    ),
    embedding=ModelEndpoint(
        os.environ["NEMOTRON_BASE_URL"], "nemotron-3-embed-1b"
    ),
    admin_email=os.environ["AUTO_ONTOLOGY_ADMIN_EMAIL"],
    admin_password=os.environ["AUTO_ONTOLOGY_ADMIN_PASSWORD"],
)

service.migrate()
with service:
    print(service.url)
    service.wait_until_queryable(timeout=1800)
    input("Press Enter to stop the service. ")
```

## 3. Wire migration, startup, and shutdown

- Implement the shared catalog URL setting described in
  [Design choices](design-choices.md#configuration-and-migration). Use
  `CONNECTION_STRINGS` for the supplied source URL. Keep credentials out of
  diagnostics and report connection failures by role.
- In `migrate()`, check the catalog's privileges and pgvector availability.
  Fail early if a populated legacy frontend table requires a data migration.
  Apply Alembic to head, create the `frontend` schema as needed, and invoke the
  bundled Prisma CLI without accepting data loss. If Prisma fails after
  Alembic succeeds, report the failing phase and make a repeat call resume
  from the applied revision. [Prisma CLI reference](https://www.prisma.io/docs/orm/v7/reference/prisma-cli-reference#db-push)
- In `start()`, check Node.js, available ports, catalog schema compatibility,
  source connectivity, and the configured model endpoints. Give a clear
  `migrate()` instruction for a stale catalog. Start the backend and ingestion
  worker with the installed Python interpreter, then launch the packaged Node
  server with the runtime app origin and backend URL. After frontend health
  and admin sign-in succeed, enable semantic compilation through the existing
  settings API if needed. Return control to the caller while compilation runs.
- Have `wait_until_queryable()` poll the authenticated semantic status
  endpoint and report the current compilation result, timeout, or child
  process failure. On a partial startup failure, close any processes started
  by this instance. Make `stop()` repeatable, stopping the frontend first and
  giving each process time to exit before forcefully ending it.
  [Existing API specification](../../openapi/auto-ontology-api.json)

## 4. Verify and deliver

Build the local `.whl` and install it with `python -m pip install <wheel>`
in clean WSL virtual environments for Python 3.12 and 3.13. Run from a
directory outside the checkout. Document the Node.js and Python dependency
prerequisites, both database URLs, WSL-reachable model endpoints, and the
explicit migration step.

| Verification | Expected result |
| --- | --- |
| Start with an empty dedicated catalog. Run `migrate()`, start, then repeat migration after shutdown. | The first start reports the schema requirement. Both migrations succeed and a catalog row created after the first start remains present. |
| Sign in to the bundled UI and wait for Chinook ingestion and semantic compilation. | The UI's static assets load, authenticated API calls succeed, and all 11 Chinook tables appear. |
| Ask Chat to count tracks, sum invoice totals, and find the artist with the most tracks. | The generated SQL and returned rows match PostgreSQL results of **3,503 tracks**, **2,328.60 in invoice sales**, and **Iron Maiden with 213 tracks**. |
| Exercise an occupied port, an invalid catalog URL, and an embedding response with the wrong dimension. | Startup reports the failing prerequisite and releases any process it started. |
| Stop twice and restart with the same configuration. | The service ports close on stop. Both databases remain reachable, and restart reuses the catalog and the packaged UI. |

Use a dedicated acceptance catalog and a read-only connection to the
[Chinook v1.4.5 fixture](https://github.com/lerocha/chinook-database/releases/tag/v1.4.5).
See [Architecture](architecture.md) for the complete runtime flow.
