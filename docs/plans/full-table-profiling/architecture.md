<!--
SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Full-table profiling architecture

*Proposed architecture · [Design choices](design-choices.md) · [Implementation plan](implementation-plan.md)*

An analyst should be able to open a catalog table and answer three questions.
How many rows contain missing or blank values? How are numeric values distributed?
Which observations support the ontology's interpretation of the table? Every
answer should identify the source, the rows examined and the time of the scan.

## Where profiling fits

Today, [semantic compilation](../../architecture.md#generate-an-ontology)
reads up to 1,000 rows per table. The [column profiler](../../../auto_ontology/semantic/visit_enter.py)
drops NULLs before calculating the share of distinct values and finding common
values. It also infers date formats. Separate probes look for rare categories
and evidence for joins. The catalog's `is_nullable` field describes what the
schema permits. It cannot tell an analyst how often a value is missing.

The compiler normally visits tables that have no term yet. Give the ingestion
service a separate profiling job so an administrator can refresh statistics
for an existing term without resetting the semantic layer. Keep today's
sampling and **Distinct Value Scanning** settings unchanged on upgrade.

```mermaid
flowchart TD
    source[("Source database")]
    ingest["Catalog ingestion"]
    catalog[("PostgreSQL catalog")]
    ui["Data Profiling view"]
    web["Next.js authorization gateway"]
    api["FastAPI backend"]
    schedule["Optional refresh schedule"]
    worker["Profiling job in the ingestion service"]
    checks["Pattern and anomaly checks"]
    compiler["Semantic compilation"]
    ontology["Ontology and question answering"]

    source -->|schema and keys| ingest
    ingest -->|tables, columns and tags| catalog
    ui -->|select tables and coverage| web
    web -->|authorized request| api
    api -->|queue a run| catalog
    schedule -->|queue due tables| catalog
    catalog -->|claim work and verify scope| worker
    worker -->|read-only aggregate SQL| source
    source -->|aggregate results| worker
    worker --> checks
    checks -->|publish profiles and findings| catalog
    catalog -->|profiles and history| api
    api -->|results through gateway| web
    web --> ui
    catalog -->|eligible summaries| compiler
    compiler --> ontology
```

## From a request to a profile

1. **Select scope.** An administrator selects catalog table IDs from one
   connection and chooses sampled or full coverage. The backend resolves the
   IDs and records the request. The browser supplies no SQL or credentials.
2. **Check eligibility.** The worker checks the current connection, schema
   allowlist, table filters, column tags and connector capabilities. It skips
   ambiguous connections and excluded tables. It omits PII-tagged columns
   from every expression and skips the table if tag lookup fails.
3. **Measure.** The PostgreSQL connector runs bounded, read-only aggregate
   queries against one consistent snapshot per table. Group compatible
   aggregates to reduce repeated reads. Keep raw rows in the source. Record
   the actual number of rows examined and the requested coverage.
4. **Interpret.** Deterministic rules produce findings linked to their metrics
   and thresholds. Relationship checks run only for eligible pairs in scope.
   A proposed key or an unusual distribution remains a hypothesis for review.
5. **Publish.** Recheck scope and tags. Write the complete table profile,
   column profiles and findings in one catalog transaction. Make successful
   tables available immediately. A failed table keeps its previous successful
   profile and shows the failed attempt separately.
6. **Consume.** The dashboard reads the stored profile. The next compilation
   of an eligible table can use a short summary. A profile refresh alone
   never invokes the model, rewrites a term or changes certification.

## Catalog and job lifecycle

Extend the [SQLAlchemy Core catalog](../../../auto_ontology/dal/schema.py)
through an additive Alembic migration. Keep profiling history separate from
the [existing sample fields](../../../auto_ontology/dal/datasources.py) so
sample estimates and full counts can coexist.

| Proposed record | Contents |
| --- | --- |
| Profiling run | Requester or schedule, connection, selected tables, mode, status, timestamps and cancellation request |
| Table profile | Run and catalog table IDs, source and schema fingerprint, coverage, row count, snapshot time, completion state and safe failure category |
| Column profile | Table profile and column IDs, data type, metric version, counts, distributions and reasons for unavailable metrics |
| Finding | Source profiles and columns, measured evidence, rule version, threshold and explanation |

Use the run and table IDs to prevent duplicate publication on retry. Workers
claim queued work with an expiring lease. Mark abandoned attempts failed after
lease expiry and require a fresh scan for a new snapshot. Never combine counts
from different attempts.

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Running : worker claims run
    Queued --> Cancelled : cancelled before start
    Running --> Succeeded : all tables published
    Running --> Partial : some tables published before failure
    Running --> Failed : no table published
    Running --> Cancelled : stop requested
```

On cancellation, stop dispatching work, cancel the current statement where
supported and discard unpublished results. Completed table profiles remain
available. A timeout, permission error or unsupported type must never turn
into a zero count. Profiling failures do not block catalog ingest, compilation
or chat.

## Proposed web interface

Expose these operations through the authenticated Next.js gateway. Reuse the
[existing permissions](../../../frontend/auth/access.json). The backend reads
the catalog and queues work there for the internal ingestion service. Keep
the worker private and MCP read-only.

| Proposed operation | Permission | Result |
| --- | --- | --- |
| `POST /api/profiling/runs` | `semanticCompilation:manage` | Accept selected table IDs and mode. Return HTTP 202 and a run ID. |
| `GET /api/profiling/runs/{run_id}` | `semanticCompilation:manage` | Return progress, per-table outcomes and safe error categories. |
| `POST /api/profiling/runs/{run_id}/cancel` | `semanticCompilation:manage` | Request cancellation and return the current state. |
| `GET /api/profiling/tables/{table_id}` | `catalog:read` | Return an authorized profile, columns and findings. Allow selection by run ID. |
| `GET /api/profiling/tables/{table_id}/history` | `catalog:read` | List dated profiles, coverage and changes between comparable runs. |
| `GET` and `PUT /api/profiling/settings` | `semanticCompilation:manage` | Read and change profiling, summary use and per-connection schedules. |

Open **Data Profiling** from the table detail view. Show coverage, collection
time, row count and latest attempt first. Let readers inspect missingness,
distributions and findings by column, then compare two runs. A sampled result
always displays its sample size. The UI distinguishes a measured zero from
an unavailable metric and marks older results when a refresh fails. Display
the latest successful full and sampled results separately. Default to full
when both exist.

Use the [metric definitions and safeguards](design-choices.md) for both the UI
and model summaries. The [seven phases](implementation-plan.md) introduce
the worker and tests before exposing these routes or enabling schedules.
