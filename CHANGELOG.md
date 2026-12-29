<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Py-Ontology changelog

These notes cover the standalone [Py-Ontology package](https://pypi.org/project/py-ontology/),
which builds on [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology).

## 1.5.1 (2026-12-29)

Changes since [1.4.0](https://pypi.org/project/py-ontology/1.4.0/).

### Configure models from the terminal

- `py-ontology start` accepts `--reasoning-model`, `--reasoning-endpoint`,
  `--embed-model` and `--embed-endpoint`. The two embedding flags also work
  with `py-ontology reindex`.
- Switch models at a configured endpoint for one run with a single flag,
  for example `py-ontology start --config ontology.toml --reasoning-model chat-b`.
  Changing the URL requires a model ID and leaves the previous key behind.
  See the [configuration examples](docs/plans/py-ontology/local-api.md#configure-models-at-startup)
  for environment variables, Python, TOML and the CLI.

### Review definitions and relationships

- The compiler checks newly generated definitions against source evidence.
  **Needs review** flags a concern. **Automatically repaired** identifies
  a correction that passed a second check. Both show the reason.
  Human certification remains separate. These checks can add calls to
  the reasoning model and incur provider charges.
- Native model exports include review and repair reasons. Importing a
  review reason can flag an uncertified definition for review.
- Named composite foreign keys keep their column pairs together through
  model export and import. The upgrade restores names where the catalog
  retained enough information.
- PostgreSQL connections can restrict ingestion to selected schemas.
  Use the exact spelling and case of quoted schema names.

### Inspect chat answers

- Saved answers retain their source database. Source links use that
  context to distinguish tables with the same name in different databases.
- Chat shows result table titles and improved chart labels. The sidebar
  limits bulk deletion to the conversations it displays.

### Upgrade from 1.4.0

1. Stop the service and back up the entire private instance directory,
   including `settings.key` if present. Keep a copy of the old package.
2. Install the new wheel in a Python 3.12 or 3.13 virtual environment.
   Start with the same `--data-dir` and model settings. The service backs
   up the SQLite database and applies schema changes on first open.
3. Check **Settings → Connections → Setup status**. If you also change
   the embedding model or endpoint, you may need to
   [rebuild the index](docs/plans/py-ontology/local-api.md#change-the-embedding-model).

To roll back, stop the service and reopen a separate copy of your
pre-upgrade directory with 1.4.0. The older package cannot open the
upgraded schema.
