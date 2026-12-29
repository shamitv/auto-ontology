<!--
SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Local infrastructure

The Chinook proof of concept runs the Auto Ontology backend, UI, ingestion
worker, and PostgreSQL in a dedicated Compose project. Use the
[Chinook launcher](../dev_tools/chinook_poc.sh) to seed the database and check
the models. For Helm and other deployment options, see
[Deployment](../DEPLOYMENT.md) and the
[setup skill](../skills/nvidia-ontology-setup/SKILL.md).

## Local PC configuration

Use the repository's ignored `.env` file for the actual settings. Keep any
notes about the local WSL distribution or checkout location in that same
ignored file as comments. Use `.env.example` as a reference for variable
names. The Chinook launcher generates its own `.env` on first run and requires
the Chinook environment marker it adds at the top.

| Settings in `.env` | How the Chinook stack uses them |
| --- | --- |
| `APP_URL` | Browser origin for auth. The Chinook Compose overlay publishes port 3000 on loopback. The generated value is `http://localhost:3000`. |
| `REASONING_*`, `NON_REASONING_*`, `EMBED_*` | Set each role's `_ENDPOINT`, `_MODEL`, and `_API_KEY` for the servers on your PC. Where roles share a value, you can set the corresponding `DEFAULT_MODELS_*` variable. |
| `EMBED_DIMENSIONS` | Set this to the model's output width before the first ingest (1–4,000, default 2,048). The launcher checks both query and passage vectors. Existing vector tables keep their original width. |
| `WINDOWS_MODEL_HOST` | The launcher refreshes the WSL gateway address. For Windows-hosted models, use the Compose alias `windows-models` in the model endpoints, with the ports and API paths your servers use. |
| `POSTGRES_*`, `CHINOOK_READER_PASSWORD`, `CONNECTION_STRINGS` | The generated values configure the catalog and Chinook source. `postgres:5432` is the database address on the Compose network. |
| `AUTO_ONTOLOGY_ADMIN_EMAIL`, `AUTO_ONTOLOGY_ADMIN_PASSWORD`, `AUTH_SECRET` | The generated admin credentials and authentication secret. Sign in with the admin credentials from this file. |
| `PGADMIN_EMAIL`, `PGADMIN_PASSWORD` | Keep the generated password set. Compose requires it even when pgAdmin is disabled. Set a valid email address if you enable the `tools` profile. |

Store any machine-specific Compose overrides in an ignored local file.

## Start and verify

Start your local model servers so WSL can reach them. Open a shell in a WSL
distribution with NAT networking and Docker Compose. From the checkout root,
run:

```bash
bash dev_tools/chinook_poc.sh serve
```

On a fresh checkout, this creates `.env` and reports the missing model
settings. Fill them in and rerun the command. If you already have a
Chinook `.env`, reuse it. If you previously omitted `PGADMIN_PASSWORD`, set
it to a new random password before running the launcher.

The launcher applies the Compose migrations, seeds Chinook when needed,
and checks tool calls, structured output, and embeddings. Leave the `serve`
session open while using the UI.

Open the `APP_URL` from `.env`, sign in, and ask **How many tracks are in
Chinook?** A working stack should answer **3,503**.

If the app cannot connect to Chinook or resolve `windows-models`, run
`docker compose ls` and confirm you started the `auto-ontology-chinook` project.
The base Compose project uses a separate database volume and does not apply
the Chinook overlay. If either model endpoint fails, check that the Windows
server is reachable from WSL and that its configured endpoint, model ID and
key match the corresponding settings in `.env`.

## Stop

From the same checkout, run:

```bash
bash dev_tools/chinook_poc.sh down
```

This stops the Chinook project and preserves its database volumes.
