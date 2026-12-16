<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Native Auto Ontology package architecture

*Proposed architecture*

The local `auto-ontology-server` wheel will install a Python service API, the
FastAPI backend and ingestion worker, and a built Next.js application. A Python
caller will supply a source database URL, a catalog database URL, and model
endpoints. The initial target is x86-64 Ubuntu 24.04 on WSL 2 with Python 3.12
or 3.13 and Node.js 22.

## Components and boundaries

```mermaid
flowchart LR
    caller["Python caller"]
    browser["Browser"]

    subgraph wsl["WSL instance"]
        subgraph install["Installed wheel"]
            service["AutoOntologyService"]
            assets["Standalone UI and migration assets"]
        end
        web["Next.js UI and auth gateway<br/>127.0.0.1:3010"]
        api["FastAPI backend<br/>127.0.0.1:3011"]
        ingest["Ingestion and semantic compilation<br/>127.0.0.1:3012"]
    end

    catalog[("PostgreSQL catalog<br/>with pgvector")]
    source[("Source database<br/>Chinook in acceptance testing")]
    chat["Configured chat endpoint"]
    embed["Configured embedding endpoint"]

    caller -->|configure and start| service
    service -->|load packaged assets| assets
    service -->|start Node process| web
    service -->|start Python process| api
    service -->|start Python process| ingest
    service -->|explicit migrate call| catalog
    browser -->|sign in and ask questions| web
    web -->|sessions and settings| catalog
    web -->|authorized requests| api
    api -->|trigger compilation| ingest
    api -->|read ontology and vectors| catalog
    ingest -->|write metadata and vectors| catalog
    ingest -->|read schema and sample rows| source
    api -->|run read-only SQL| source
    api -->|reasoning and answer generation| chat
    ingest -->|semantic compilation| chat
    api -->|embed questions| embed
    ingest -->|embed catalog and ontology entries| embed
```

The caller operates both databases. The catalog holds the app's users,
sessions, settings, conversations, ontology, and embeddings. Alembic manages
the backend catalog schema and Prisma manages the frontend schema. The source
keeps the records users want to query. Give Auto Ontology a read-only source
role, as in the Chinook POC.

The browser uses the Next.js origin for both the UI and its API. Next.js checks
sessions and authorization before forwarding requests. The FastAPI and
ingestion listeners stay on loopback as internal service endpoints. The model
endpoints can run on the Windows host or anywhere else reachable from WSL.

## Runtime flows

1. **Initialize the catalog.** The caller invokes `migrate()` separately from
   startup. It initializes the backend and frontend schemas using the
   catalog database URL.
2. **Start and ingest.** `start()` verifies the catalog schemas, checks model
   connectivity, and starts the three processes. The ingestion worker reads
   the source schema and sample data. The service enables semantic compilation
   through the authenticated settings API and exposes its progress through
   `wait_until_queryable()`.
3. **Answer a question.** The signed-in browser asks a question through the
   gateway. The backend embeds the question, retrieves the relevant metadata
   and terms, asks the chat model to generate SQL, and runs that SQL against
   the source. The gateway streams the answer, SQL, and result rows to the
   browser.
4. **Stop.** The service shuts down its child processes and releases their
   ports. Both databases remain under the caller's control.

Related plans are [Design choices](design-choices.md) and
[Implementation plan](implementation-plan.md). See also
[Auto Ontology architecture](../../architecture.md),
[Authentication](../../authentication.md), and
[Conversation API](../../conversation-api.md).
