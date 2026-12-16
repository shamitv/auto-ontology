<!--
SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Architecture for full-table profiling and business rule discovery

*Phases 1–6A implemented · Phase 7 planned · [Design choices](design-choices.md) · [Implementation plan](implementation-plan.md)*

An analyst investigating a shipment quantity needs to know what one row
represents. Adding updates makes sense for individual dispatches. A running
total calls for the latest update. Both readings can fit an open order.
The system should test them against independently received goods on completed
orders and show where each reading holds or the evidence runs out.

Use three distinct operations. **Profile** measures data. **Discover** tests
proposed interpretations. **Review** decides which supported rules can enter
the existing publication workflow. A profile refresh never changes an
approved definition.

## Where profiling fits

Today, [semantic compilation](../../architecture.md#generate-an-ontology)
reads up to 1,000 rows per table. The [column profiler](../../../auto_ontology/semantic/visit_enter.py)
drops NULLs before calculating the share of distinct values and finding common
values. It also infers date formats. Separate probes look for rare categories
and evidence for joins. The catalog's `is_nullable` field describes what the
schema permits. It cannot tell an analyst how often a value is missing.

The compiler normally visits tables that have no term yet. The ingestion
service runs profiling separately. [Phase 5](implementation-plan.md#phase-5-use-profile-evidence-during-semantic-compilation)
adds two independent options. The compiler can use eligible profile summaries
and reviewers can inspect existing terms without resetting them. Chat can
run a separately approved and activated calculation. [Phase 6](implementation-plan.md#phase-6-expose-the-dashboard-and-authenticated-apis)
adds a dashboard and authenticated operations. [Phase 6A](#enforcement-in-phase-6a)
applies reviewed constraints to generated SQL and new SQL attributes. Scheduling
remains in Phase 7.

```mermaid
flowchart TD
    source[("Source database")]
    ingest["Catalog ingestion"]
    catalog[("PostgreSQL catalog")]
    ui["Discovery dashboard"]
    web["Next.js authorization gateway"]
    api["FastAPI backend"]
    schedule["Phase 7 schedule"]
    worker["Profiling and discovery jobs in the ingestion service"]
    checks["Key, time and reconciliation checks"]
    review["Human review and governed publication"]
    compiler["Semantic compilation"]
    ontology["Ontology and question answering"]

    source -->|schema and keys| ingest
    ingest -->|keys, tags and documentation| catalog
    ui <-->|requests and results| web
    web <-->|authorized operations| api
    api <-->|jobs and history| catalog
    schedule -.->|due tables| catalog
    catalog -->|queued work| worker
    worker <-->|read-only aggregates| source
    worker --> checks
    checks -->|profiles and findings| catalog
    catalog -->|eligible observations| compiler
    catalog -->|supported proposals| review
    review -->|activated calculations| ontology
    review --> constraints["Phase 6A active constraints"]
    constraints -->|check SQL attributes| compiler
    constraints -->|retrieval and validation| ontology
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
4. **Segment.** Compute distributions by eligible source, period and unit.
   Link each finding to its denominator, coverage and threshold. Record
   physical blanks separately from proposed meanings such as an open interval.
5. **Publish.** Recheck scope and tags. Write the complete table profile,
   column profiles and findings in one catalog transaction. Make successful
   tables available immediately. A failed table keeps its previous successful
   profile and shows the failed attempt separately.
6. **Consume.** The dashboard reads the stored profile. When summary use is
   enabled, the next compilation of an eligible table can use a short factual
   summary. Profiling runs without a model. Discovery is a separate request.

## From a finding to a reviewed rule

```mermaid
flowchart TD
    input["Approved metadata and eligible profiles"] --> checks["Check identity, grain, time and coverage"]
    checks --> predefined["Predefined comparisons"]
    checks -->|opt in| model["LLM proposes competing interpretations"]
    predefined --> validate["Resolve catalog IDs and validate bounded SQL"]
    model --> validate
    validate -->|eligible| run["Compare alternatives and controls in one read-only snapshot"]
    validate -->|blocked| gap["Record the limitation"]
    run --> assess["Evaluate independent evidence"]
    assess -->|one reading supported| proposal["Propose a scoped rule"]
    assess -->|conflict, tie or missing evidence| gap
    gap --> queue["Review queue"]
    proposal --> queue
    queue -->|approve supported version| publish["Stage, verify and publish"]
    queue -->|reject or request more evidence| history["Record decision and retain alternatives"]
    publish -->|readback succeeds| reuse["Eligible for semantic reuse"]
```

1. **Identify the population.** Use source metadata to distinguish an event
   from a reporting copy. Preserve the complete ordered key, business role,
   unit and time basis. Use only selected, authorized tables on one connection.
2. **Propose alternatives.** Run deterministic checks independently. The
   optional model may nominate competing formulas, applicable populations
   and a separate source of evidence. It has no database credentials.
3. **Test against the source.** Generate read-only comparisons from validated
   proposals. Remeasure all sides and controls in one bounded PostgreSQL
   transaction per comparison. Earlier profiles help select candidates.
   Their aggregates may come from different snapshots and cannot establish
   agreement. End the transaction before model calls or human review.
4. **Explain the result.** Show which observations distinguish the alternatives,
   where they agree, counterexamples and what remains unknown. Follow the
   [evidence rules](design-choices.md#evaluating-competing-interpretations).
   A reviewer can ask for more evidence or reject a version. Only a supported
   version can be approved for a particular population and effective period.
5. **Publish separately.** Stage approved definitions using the
   [governed publication workflow](../../../skills/nvidia-ontology-management/references/publication.md).
   Validate derived SQL, compare persisted definitions with the reviewed
   version and check fresh answers before enabling reuse. If a rule cannot
   be represented or verified, keep it out of use and record the gap.
   Approval leaves the term and its certification unchanged.

### Governed calculations in Phase 5

A [definition](../../../auto_ontology/ingestion_service/discovery/definitions.py)
binds the term, question and aliases to the source, issuer digest, UTC window,
population, ordered key, unit, permitted joins, formula, aggregation limits
and versioned evidence for each alternative. Approval records the exact
definition ID and hash. The
[publication service](../../../auto_ontology/ingestion_service/discovery/publication.py)
reconstructs the definition and SQL at readback. A private verification
records hashes of the tested question, SQL, rows and answer along with a
negative scope check. Only activation makes the version available to chat.

On each matching request the [SQL compiler](../../../auto_ontology/ingestion_service/discovery/governed_sql.py)
rebuilds the calculation from validated catalog bindings. It checks the live
schema and reruns the alternatives, controls and target query in one bounded
read-only snapshot. The result must contain 1–100 complete rows at the
reviewed grain. Chat rechecks the version before returning the answer.
Changes in scope, newer evidence or withdrawal prevent reuse. A PII purge
removes dependent definitions and leaves [question and alias digests](../../../auto_ontology/utils/discovery_intents.py)
scoped to the source so the same request cannot fall through to generated SQL.

### Enforcement in Phase 6A

A reviewed calculation answers a particular question. A reviewed constraint
can protect a measure across many questions. For example, a request for
merchandise totals by month and a request for those totals by product both
need to count each web order line once when combining orders with shipments.

```mermaid
flowchart TD
    question["Question or follow-up"] --> route{"Governed question?"}
    route -->|Yes| governed["Return governed answer, clarification or refusal"]
    route -->|No| retrieve["Retrieve authorized terms, measures and join paths"]
    rules[("Versioned constraints and scope")] --> retrieve
    retrieve --> generate["Generate SQL at the requested grain"]
    generate --> validate{"Check SQL against current bindings and rules"}
    rules --> validate
    validate -->|Pass| execute["Execute read-only SQL"]
    execute -->|Exploratory rows| generate
    execute -->|Final rows| answer["Return answer with permitted provenance"]
    validate -->|Correctable violation| retry{"Budget remaining?"}
    retry -->|Yes| fix["Explain required keys, grain or filters"]
    fix --> generate
    retry -->|No| block["Withhold result and explain the limitation"]
    validate -->|Unresolved scope or invalid rule| block
```

The diagram shows the enabled path. Each constraint version links the
catalog bindings and evidence to its review and publication history. The
validator resolves the statement's actual references independently of the
model's retrieval choices. It applies the [same policy](design-choices.md#semantic-enforcement-in-phase-6a)
to exploration and final submission. A failed check returns no source rows.
The [Phase 6A workflow](implementation-plan.md#phase-6a-semantic-integration-and-sql-enforcement)
defines the correction loop and release tests.

The [catalog service](../../../auto_ontology/semantic/constraints/service.py)
stores the reviewed definition separately from the term. The [compiler](../../../auto_ontology/semantic/sql_attribute_suggester.py)
rechecks bindings on incremental passes, filters unsafe query history before
ranking expressions and supplies active guidance to the linked term. It
checks the generated SQL again before storing an automatic attribute from
query history, a table or a bridge. No certified text or existing attribute
is overwritten. The [retrieval path](../../../auto_ontology/retrieval/text_to_sql/react/enforcement.py)
gets current rules as terms and join paths come into view.

The [SQL validator](../../../auto_ontology/retrieval/text_to_sql/react/constraint_sql.py)
tracks source columns separately from aliases and transformed expressions.
The execution check binds the caller, connector, SQL and applicable versions.
The worker rechecks them before execution and before returning rows.
A correction must preserve the requested measures, grouping, filters and
units. Chat uses the executed rows and identifies the applicable version.
Follow-ups retrieve current evidence again.

## Catalog and job lifecycle

Extend the [SQLAlchemy Core catalog](../../../auto_ontology/dal/schema.py)
through an additive Alembic migration. Keep profiling history separate from
the [existing sample fields](../../../auto_ontology/dal/datasources.py) so
sample estimates and full counts can coexist.

| Proposed record | Contents |
| --- | --- |
| Profiling or discovery run | Requester or schedule, connection, selected tables, coverage, model opt-in, budgets, status, timestamps and cancellation request |
| Table profile | Run and catalog table IDs, source and schema fingerprint, coverage, row count, snapshot time, completion state and safe failure category |
| Column profile | Table profile and column IDs, data type, metric version, counts, distributions and reasons for unavailable metrics |
| Finding | Source profiles and columns, measured evidence, rule version, threshold and explanation |
| Relationship profile | Constraint identity, ordered column pairs, direction, business role, key scope, match counts and before/after totals |
| Historical segment | Source, grouping, unit, time basis, observed interval, supporting population and candidate boundary |
| Hypothesis version | Proposed expression, population, grain, validity, independent comparison, alternatives and origin |
| Reconciliation and evidence | Snapshot, participating IDs, check version, query fingerprint, units, controls, signed and absolute discrepancies, counterexamples and limitations |
| Review decision | Exact hypothesis version, reviewer, rationale, action, time, successor and optional definition ID and hash |
| Definition and publication | Immutable scoped interpretation, reviewed version, SQL hash, status and verification, activation or withdrawal receipt |
| Semantic constraint (Phase 6A) | Versioned relationship and measure bindings, applicability, allowed grain and joins, dependencies, evidence, review and publication receipts, suspension reason |

Use the run and table IDs for profile writes and the run and comparison IDs
for discovery writes. Publish one comparison and all its alternatives
atomically. Never publish the winning alternative alone. Workers
claim queued work with an expiring lease. Mark abandoned attempts failed after
lease expiry and require a fresh scan for a new snapshot. Never combine counts
from different attempts.

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Running : worker claims run
    Queued --> Cancelled : cancelled before start
    Running --> Succeeded : all requested work completed
    Running --> Partial : some work completed before failure
    Running --> Failed : no work completed
    Running --> Cancelled : stop requested
```

On cancellation, stop dispatching work, cancel the current statement where
supported and discard unpublished results. Completed table profiles remain
available. A timeout, permission error or unsupported type must never turn
into a zero count. Profiling failures do not block catalog ingest, compilation
or chat. A completed comparison can legitimately conclude that evidence
is insufficient. Keep the execution status separate from that conclusion.

## Authenticated web interface

Phase 5 exposes [publication operations](implementation-plan.md#publish-and-withdraw)
through the authenticated Next.js gateway with `analysis:manage`. Phase 6
adds profiling and review operations under the [existing permissions](../../../frontend/auth/access.json).
The gateway forwards the authenticated identity. The [backend](../../../auto_ontology/server/profiling/router.py)
checks the current role and source scope, reads the catalog and queues work
there for the [ingestion service](../../../auto_ontology/ingestion_service/profiling_jobs.py).
The worker remains private and MCP remains read-only.

| Operation | Permission | Result |
| --- | --- | --- |
| `GET /api/profiling/inputs` | `semanticCompilation:manage` | List eligible tables and columns for a table ID or a full profile ID. |
| `POST /api/profiling/runs` | `semanticCompilation:manage` | Accept selected table IDs and mode. Return HTTP 202 and a run ID. |
| `GET /api/profiling/runs/{run_id}` | `semanticCompilation:manage` | Return progress, per-table outcomes and safe error categories. |
| `POST /api/profiling/runs/{run_id}/cancel` | `semanticCompilation:manage` | Request cancellation and return the current state. |
| `GET /api/profiling/tables/{table_id}` | `catalog:read` | Return an authorized profile, columns and findings. Allow selection by run ID. |
| `GET /api/profiling/tables/{table_id}/history` | `catalog:read` | List dated profiles, coverage and changes between comparable runs. |
| `GET` and `PUT /api/profiling/settings` | `semanticCompilation:manage` | Configure profiling, summaries, model proposals and limits independently. |
| `POST /api/profiling/discovery_runs` | `semanticCompilation:manage` | Select full profiles and checks. Optionally request model proposals. Return HTTP 202 and a run ID. Reuse run status and cancellation. |
| `GET /api/profiling/tables/{table_id}/relationships` | `catalog:read` | Show authorized key groups, cardinalities and the impact of joins. |
| `GET /api/profiling/hypotheses` | `catalog:read` | Filter visible interpretations by profile, discovery run, database, table, or scope (kind or verdict). |
| `GET /api/profiling/hypotheses/{hypothesis_id}/evidence` | `catalog:read` | Return permitted aggregate comparisons and limitations for the requested version. |
| `POST /api/profiling/hypotheses/{hypothesis_id}/definition_preview` | `catalog:edit` | Preview the contract and its hash for a supported reading and a term restricted to the participating tables. |
| `POST /api/profiling/hypotheses/{hypothesis_id}/reviews` | `catalog:edit` | Record a version-specific approval, rejection or request for evidence. Reject stale decisions. |
| `GET /api/profiling/constraints?table_id=…` | `catalog:read` | List permitted versions, enforcement status and review candidates for administrators. |
| `POST /api/profiling/constraints/preview` | `catalog:edit` | Resolve evidence, keys, conditions, term and measure into a versioned preview. |
| `POST /api/profiling/constraints/reviews` | `catalog:edit` | Record approval, rejection or a request for evidence against an unchanged preview. |
| `POST /api/profiling/constraints/publications` | `analysis:manage` | Stage, verify, activate or withdraw the specified version. |

The gateway supplies the caller's identity for both stateless and conversational
requests. Administrators have catalog-wide access subject to source and PII
eligibility. Viewer access to a constraint requires all participating tables
to be covered by enabled zones. This installation shares enabled zones across
viewers. Missing identity, a revoked role or an empty grant cannot authorize
a protected query. MCP remains read-only.

## Discovery dashboard

Open **Data → table details → Table discovery**. Recheck access to all contributing
sources on each read. Catalog permissions alone do not authorize disclosure
of restricted evidence. A hidden input must not be recoverable from a total,
comparison or review comment. The [viewer projection](../../../auto_ontology/server/profiling/privacy.py)
withholds sensitive breakdowns with groups of 1–9, their complements and
related totals. Viewer responses omit reviewer identities, free text and
binding details. Changes in table eligibility or PII policy can also invalidate
an older result for administrators.

| View | Question answered |
| --- | --- |
| Data Profile | How many rows were examined, when, and how are values distributed? |
| Data Quality | Is this an observed zero, a missing field, an absent record or an unavailable measurement? |
| Relationships | Which columns identify an event, and how many records or monetary units does a join drop or repeat? |
| Historical Analysis | When did coverage, mappings or a candidate rule change within a source? |
| Business Rules | What supports each interpretation, where does it apply and what contradicts it? |
| Review Queue | What needs a decision, more evidence or a separate publication check? |

Display full and sampled results separately, defaulting to full when both
exist. Show sample size, last successful snapshot and latest attempt,
including failed refreshes. Permit comparisons only between compatible runs.

**Relationships** distinguishes observed cardinality from
active join and aggregation requirements. **Review Queue** shows the
evidence, affected measures and reasons for suspension. Chat explains
which rule required a correction or prevented an answer. Apply the same
[privacy safeguards](design-choices.md#privacy-and-semantic-use) to all
three views, including any explanation sent back to the model.
