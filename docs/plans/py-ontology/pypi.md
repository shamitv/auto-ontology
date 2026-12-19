<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Py-Ontology

Explore a database in your browser, review its semantic model and ask questions
in natural language. Py-Ontology runs FastAPI, a compiled React UI, background
workers and its own SQLite database on your machine.

## Start a local instance

Use CPython 3.12 or 3.13 on Linux x86-64. In a new virtual environment, install
the package and start the service.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install py-ontology
py-ontology start --data-dir ./ontology-data --port 0
```

Enter the first administrator's email and a password of at least 12 characters.
Open the printed loopback URL and sign in. The UI runs on the same port.
You need neither a container engine nor a JavaScript runtime.

1. Under **Settings → Models**, configure a reasoning model with structured
   output and tool calling, plus an embedding model. Enter the OpenAI-compatible
   endpoint URLs, model IDs and any required API keys.
2. Under **Settings → Connections**, test and save a read-only connection.
   For SQLite or DuckDB, use the absolute path of a separate source file
   outside the private instance directory.
3. Watch setup progress. Ingestion and semantic compilation start automatically
   when the required settings are available. Open **Chat** when a source is ready.

Only configure trusted model providers. They may receive schema details, sample
values, questions and query results. Press Ctrl+C to stop. Keep the entire
instance directory private, including its credential encryption key. Stop the
service before backing up the directory.

Chat reviews each eligible SQL proposal in a fresh call to the generating
model. This takes time and may incur API charges. To use another model,
choose **Settings → Models → SQL reviewer → Use separate reviewer**. The
reviewer receives the question, SQL, query purpose and permitted catalog,
relationship and column profile information. It needs structured JSON output.
Choose **Use generating model** and save to restore the default.

## Run from Python

After completing setup, reuse the same directory from a Python program.

```python
from py_ontology import OntologyService

with OntologyService(data_dir="./ontology-data", port=0) as service:
    print(service.url, flush=True)
    service.wait_until_queryable(timeout=1800)
    service.wait()
```

Both distributions include third-party notices, compiled browser assets and
the matching rebuildable UI archive under `py_ontology/sources/`.
