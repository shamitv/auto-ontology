<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Py-Ontology

Py-Ontology is a standalone Python distribution of the
[NVIDIA Auto-Ontology project](https://github.com/NVIDIA/auto-ontology).
It packages the application, browser UI and background workers into a single
pip-installable package with embedded SQLite storage.

**Turn your database into business context you can reuse across AI and analytics tools.**

Connect a SQLite database and Py-Ontology drafts a data dictionary and
business glossary. Review the evidence in your browser, then reuse the same
definitions and relationships in a data catalog, an AI assistant or a
semantic model for **Snowflake Cortex Analyst**.

## Which price belongs in last quarter's sales report?

A customer bought three units at $80 each. Today's list price is $100.
Both columns are called `unit_price`. Pick the wrong one and a $240 sale
becomes $300.

Document the distinction once so the next analyst or AI assistant knows
which price to use.

| Database field or view | What your team needs to know |
| --- | --- |
| `products.unit_price` | The current list price. It can change after an order. |
| `order_lines.unit_price` | The price per unit recorded when the order was placed. |
| `order_lines.product_id` | Joins each order line to its product for reporting by category. |
| `monthly_sales` | One row per month, summing quantity × order-line price before discounts. |

Py-Ontology traces the view's SQL back to its source columns, joins, filters
and calculations. You can see how the database computes sales and decide
whether that matches your team's definition. Approve, edit or reject each
draft and review the glossary links across tables and views.

## Take that context into other systems

Open **Documentation → Export** to check coverage and review any warnings.

- **For your team and internal tools**, keep the native YAML in version
  control. It preserves the catalog, approved glossary links and approval
  records. Your own tools can read it to supply context to an AI assistant.
- **For tools that support [Apache Ossie](https://ossie.apache.org/)**,
  download the ZIP. It includes `semantic_model.yaml`, `ontology.yaml` and
  `mapping.yaml`. The semantic model carries table and field descriptions,
  keys and relationships.

### From Apache Ossie to Snowflake Cortex Analyst

Extract the ZIP and install the separate
[Apache Ossie Snowflake converter](https://github.com/apache/ossie-converters/tree/main/snowflake).
Run this command from the folder containing `semantic_model.yaml`.

```sh
ossie-snowflake ossie-to-snowflake -i semantic_model.yaml -o cortex.yaml
```

The converter creates a [Cortex Analyst](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-analyst)
model locally without copying your data to Snowflake. In the sales example,
each `unit_price` field keeps its own description, so the distinction between
list price and sale price travels with the model.

Before deployment, map the tables to your Snowflake objects and check data
types, facts and dimensions. Keep the native YAML for glossary links that
the converter omits.

## Document your first database

Use CPython 3.12 or 3.13. The package includes the browser UI, FastAPI server,
background workers and a local SQLite store. You can run it without Docker,
Podman or Node.js.

Linux, macOS and native Windows use the same wheel. Pip selects the
dependencies for your system, including `pywin32` on Windows. Use a
local disk and let the service create a new private data directory.
On Windows, use NTFS. WSL is optional.

### Linux and macOS

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install py-ontology
py-ontology start --data-dir ./ontology-data --port 0
```

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install py-ontology
.\.venv\Scripts\py-ontology.exe start --data-dir .\ontology-data --port 0
```

### First sign-in

Enter an administrator email and a password of at least 12 characters.
Open the local URL printed in the terminal and sign in.

1. Under **Settings → Models**, configure a reasoning model with structured
   output and tool calling, plus an embedding model. Enter the OpenAI-compatible
   endpoint URLs, model IDs and any required API keys.
2. In **Settings → Connections**, test and save a SQLite connection. Enter
   the absolute path to an existing file outside `./ontology-data`, such
   as `C:\Data\sales.sqlite` or `/home/me/data/sales.sqlite`.
   Py-Ontology opens it read-only and starts drafting after indexing.
3. Open **Documentation** to compare drafts with the evidence. Review linked
   terms under **Concepts**.
4. In **Chat**, ask a question you know the answer to. Inspect the generated
   SQL and results to see which fields and joins the model used.

## Model access and privacy

Choose trusted model providers. Ingestion and chat may send schema details,
sample values, questions and results to them. Sharing eligible example values
for documentation is a separate opt-in. Documentation exports omit pending
drafts and sample arrays. Check the text itself for examples before sharing.

Chat makes an extra model call to review eligible SQL, which may incur API
charges. By default the generating model reviews its own SQL. To choose
another model with structured JSON output, open **Settings → Models → SQL
reviewer → Use separate reviewer**. The reviewer receives the question,
SQL, query purpose and permitted catalog, relationship and column profiles.

## Run from Python

Stop the CLI with Ctrl+C, then reuse the configured instance from Python.

```python
from py_ontology import OntologyService

with OntologyService(data_dir="./ontology-data", port=0) as service:
    print(service.url, flush=True)
    service.wait_until_queryable(timeout=1800)
    service.wait()
```

Keep the instance directory and its credential encryption key private.
Stop the service before backing up the directory.

Both the wheel and source distribution include third-party notices, compiled
browser assets and the matching UI source archive under `py_ontology/sources/`.
