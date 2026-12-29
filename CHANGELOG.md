<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Py-Ontology changelog

These notes cover the standalone [Py-Ontology package](https://pypi.org/project/py-ontology/),
which builds on [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology).

## 1.6.0 (2026-12-29)

Changes since [1.5.1](https://pypi.org/project/py-ontology/1.5.1/).

### Reuse catalog searches

- Global search and **Discovery** show up to eight recent searches per
  account in the current browser. Select a filtered search to reopen it
  in **Discovery** with its filters applied.
- **Discovery** and **Exploration** now use the same filter menus for
  tags and certification status.

### Document wide tables and check relationships

- The compiler assigns display labels in batches of 40 columns by default.
  It considers the whole table when choosing glossary terms. Columns left
  without a label after follow-up calls keep their original names and
  appear in the compile log. Wide tables can require more model calls.
- Generated descriptions can distinguish the roles of foreign keys that
  point to the same table, such as billing and shipping addresses. The
  compiler uses only visible relationships for this context.
- With relationship validation enabled, the compiler checks that inferred
  joins have matching rows and that the target key has no duplicate
  non-null values. Names such as `customer_id` can suggest a link to
  `customers`. A name alone cannot verify the link.
- Optional value probes and foreign key checks have separate time budgets
  per source. The compile log reports skipped checks. A key check that
  times out can be retried on a later compile.

### Check model imports

A model import now fails if it would link one column attribute to multiple
physical columns. Give each column its own attribute in the YAML and
retry. A rejected import leaves the catalog unchanged.

### Upgrade from 1.5.1

1. Stop the service. Back up the entire private instance directory,
   including `settings.key` if present. Keep the 1.5.1 package available.
2. In a Python 3.12 or 3.13 virtual environment, run
   `python -m pip install --upgrade py-ontology==1.6.0`. Start the service
   with the same `--data-dir` and model settings.
3. On first open, the service creates and verifies a SQLite backup in
   `backups/` and upgrades the conversation catalog. Slack sync requires
   the server deployment and remains unavailable in the standalone package.
4. Check **Settings → Connections → Setup status** and reopen a saved chat.

To roll back, stop 1.6.0 and point 1.5.1 at a separate copy of the
pre-upgrade directory. The older package cannot open the upgraded schema.
Keep the upgraded directory if you need to recover later changes.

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
