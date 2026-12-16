<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Native pip package design choices

*Proposed design*

## Distribution and runtime

| Decision | Rationale and tradeoff |
| --- | --- |
| Extend the existing `auto-ontology-server` distribution and deliver a local `.whl`. | The backend already uses Hatchling. A local wheel keeps the current dependency on a pinned OSSIE Git revision and gives the team one application artifact to install and test. [Python build configuration](../../../pyproject.toml) |
| Run the backend and ingestion worker as Python processes and the UI as a Node.js process. | A Python caller can own the service lifecycle directly. Node.js 22 is a host prerequisite. The existing Next.js server continues to handle sign-in and route permissions. [Authentication guide](../../authentication.md) |
| Build and bundle the Next.js standalone output. | The installed UI carries its traced dependencies, `public` files, and `.next/static` assets. Build-time Node tooling stays on the build machine. Bundled native Node modules make this a platform-specific wheel. [Next.js standalone output](https://nextjs.org/docs/app/api-reference/config/next-config-js/output) |

Build and test on x86-64 Ubuntu 24.04 under WSL 2, with Python 3.12 and 3.13.
The wheel carries the application and migration resources. Install-time Python
dependencies resolve from a package index and the pinned OSSIE Git repository.
Document Git, a C compiler, and the matching Python development headers for
dependencies that build from source. The caller supplies the databases and
model endpoints.

## Configuration and migration

- **Separate database URLs.** Accept `source_database_url` and
  `catalog_database_url`. Send the source URL through the existing connection
  mechanism. Add `CATALOG_DATABASE_URL` as the explicit catalog URL for Python,
  the Next.js server, and Prisma migrations. Preserve URL encoding and
  connection options such as `sslmode`. Set `schema=frontend` for the Prisma
  CLI while retaining the other options. Continue resolving the existing
  `POSTGRES_*` settings for Compose deployments. [Connection configuration](../../connections.md)
- **Explicit schema changes.** `migrate()` is the catalog schema write path.
  The caller runs it with the instance stopped and a catalog role authorized
  for DDL. Require a dedicated PostgreSQL 17 catalog with pgvector available.
  Stop with an explanation when a legacy catalog requires a separate data
  migration to preserve its rows. During ordinary startup, check the Alembic
  revision and compare the Prisma schema through read-only checks.
  [Prisma schema comparison](https://www.prisma.io/docs/cli/v7/migrate/diff)
- **Model compatibility.** In v1, require an OpenAI-compatible chat endpoint
  that supports tool calls and structured responses, plus an OpenAI-compatible
  embedding endpoint returning 2,048 values per input. The non-reasoning role
  defaults to the reasoning endpoint. Reuse the verified local Nemotron query
  and document prefixes. Default bridge-table owner selection to the existing
  first-candidate fallback. [POC runtime configuration](../../../dev_tools/chinook_poc.sh)
- **Credentials and process ownership.** Build each child process's environment
  from the caller's parameters. Keep database URLs containing credentials,
  model API keys, and the admin password out of command arguments, object
  representations, and error messages. Persist a generated Better Auth secret
  in the instance's private state directory so restarting the service keeps
  the same signing secret. Keep one running instance per dedicated catalog.

See [Architecture](architecture.md) for process boundaries and
[Implementation plan](implementation-plan.md) for the release and test steps.
