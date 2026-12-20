<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Implementation plan for database documentation in py-ontology

[Scope and decisions](README.md) · [Qwen comparison protocol](benchmark.md)

Start with a reproducible control and a way to detect lost meaning. Build
the evidence, review and export paths before enabling automatic generation.
This keeps unfinished drafts out of the catalog while the feature develops.

The proposed sequence has eight phases. Phases 3 and 4 supply evidence
for Phase 5. Work on preserving physical structure in Phase 6 can start
after Phase 2. Complete the glossary checks before enabling the new default.
Use small, signed commits with the relevant tests alongside each change.

## Phase 1. Preserve the control and define the tests

**Outcome.** A reviewer can attribute changes to the installed packages
and inspect a failed run as easily as a successful one.

1. Preserve the original wheel before any rebuild. Record its source
   revision, SHA-256, package version, Python version and dependency set.
   Confirm the imported modules and bundled UI match that distribution.
2. Extend the [benchmark harness](../../../dev_tools/check_documentation.py)
   with separate paths for starting the current manual pass and observing
   automatic generation. Record catalog readiness, documentation state,
   model usage and each export outcome independently.
3. Implement an evaluator outside the package. Read reference DDL and
   typed rows independently. Resolve identifiers, fields and complete keys
   from each export. Freeze the scoring sheets, fixture digests, owner
   actions and run order before evaluating the revised wheel.
4. Add a small unrelated test database with changing prices, a compound
   key, two references to one table, a bridge, an empty table, quoted
   identifiers and nested views. Vary names, order and formulas in tests.
   Never use these variants in place of the intact comparison databases.

**Verify.** Extend [harness tests](../../../dev_tools/tests/test_check_documentation.py).
Detect a reused output directory, wrong import path, changed source data,
lost index, swapped key order, duplicate refresh and failed conversion.
Retain a failure record and all earlier observations when a download fails.

## Phase 2. Establish the SQLite evidence interface

**Outcome.** The same object identity follows a value from source inspection
through review and export. A new source engine can provide evidence without
changing the business logic.

1. Introduce a small source interface under `py_ontology/documentation/`
   following the [connector responsibilities](README.md#proposed-connector-interface).
   Resolve the implementation from the configured connector. Keep the
   existing local storage, visibility and authorization rules in the
   application. Unsupported connectors retain existing compilation.
2. In the [SQLite connector](../../../auto_ontology/connectors/sqlite.py),
   handle quoted identifiers safely in all metadata lookups. Read object
   kind, ordered columns, nullability, primary keys, declared unique keys
   and each foreign key's constraint ID and member position. Resolve
   implicit parent columns against ordered primary keys. Distinguish
   unconditional unique keys from partial or expression indexes.
3. Carry those groups into the local catalog or a versioned snapshot tied
   to it. Reconcile with [catalog ingestion](../../../auto_ontology/catalog/write.py).
   Do not infer group boundaries from adjacent columns. Do not turn part
   of a composite key into an independent link if a member is unavailable.
4. Update [catalog scope](../../../auto_ontology/dal/documentation.py) and
   [worker inputs](../../../py_ontology/documentation/pipeline.py) to carry
   IDs, object kind, separate names and source revision. Use the same
   permitted IDs in every stage. Include view dependency changes in stale
   checks. Reject cross-source IDs.
5. Split the engine-specific reader from shared observations and
   [evidence checks](../../../py_ontology/documentation/evidence.py).
   Preserve the dedicated read-only transaction, cancellation, restricted
   fields and current scan limits. Record full, sampled, empty, suppressed,
   unsupported and timed-out inputs distinctly. Avoid holding a source
   transaction open during model calls.

**Verify.** Run the [evidence tests](../../../dev_tools/tests/test_documentation_evidence.py)
and local catalog tests. Add a fake provider with duplicate names in two
schemas and no SQLite connection. Check that both providers resolve IDs
consistently. Test generated columns, mixed storage types, custom collations,
case differences, changed views and writes in a SQLite write-ahead log.

## Phase 3. Document what each view returns

**Outcome.** A reader can explain one row, its inputs, the population it
covers and how derived columns are computed.

1. Read allowed definitions using the connector's `get_views()`. Parse
   the query under `CREATE VIEW` locally with the existing SQLGlot dependency
   and the source dialect. Resolve aliases, common table expressions, nested
   views, qualified stars, explicit output names and subqueries against the
   snapshot. Match output columns by ordinal and verify their names.
2. Record direct and transitive input IDs per output. Separate value
   dependencies from columns used only for joins, filtering, ordering or
   grouping. Preserve arithmetic order, casts, null handling and aggregate
   functions. Bound recursion, node counts and elapsed time. Mark cycles,
   inaccessible inputs and unsupported expressions unresolved.
3. Derive row meaning from the operators. Track which joins may multiply
   rows. Distinguish a selected row, a distinct tuple, a combined set,
   a group, a scalar aggregate and a window over existing rows. A filter on
   a date does not group rows by that date. A view name cannot prove order.
4. For permitted views, use bounded read-only observations to challenge
   the interpretation. Check for constant outputs, unexpected storage
   types, duplicate candidate keys and unexpected missing values. Skip
   unsafe or overly costly reads, with a reason. Never run generated SQL,
   replay DDL or infer global uniqueness from a sample.
5. Give drafting and review the same scoped facts. Model inputs carry
   operation names, roles and references to allowed objects. Render verified
   formulas locally from the parsed expression. Preserve meaningful
   arithmetic such as a complement or percentage scale without disclosing
   arbitrary literals, comments, raw SQL or hidden dependencies.
6. Add a view detail panel in the [standalone UI](../../../frontend/standalone/documentation/).
   Display row meaning, inputs, filters, calculations, observations and
   unresolved evidence separately. Include permitted context in readable
   approved descriptions so exports remain useful outside the UI.

**Verify.** Test misleading names, nested views, alias shadowing, `DISTINCT`,
`UNION` versus `UNION ALL`, outer joins, windows, aggregates without
grouping and a view whose SQL changes without a column change. Inspect
the model request, stored evidence, UI and export for restricted content.
Use the [view checks](benchmark.md#view-checks) for the installed wheel.

## Phase 4. Explain measures and uncertainty

**Outcome.** A reader can tell what a measure describes, where it is recorded,
what units are known and which conclusions require an owner.

1. Associate each measure with its record, input IDs, type, level of
   aggregation, unit evidence and time basis. Separate monetary values,
   physical quantities, rates and counts from identifiers and flags.
2. Replace the table-wide test in [comparison rules](../../../py_ontology/documentation/rules.py)
   with a test per candidate pair or expression. An unrelated package
   description cannot veto a price comparison. Withhold quantitative claims
   if relevant currencies, units or accounting periods cannot be aligned.
   Compare raw recorded values separately from claims of economic equality.
3. Retain full-key checks, decimal arithmetic and coverage accounting.
   Count comparisons, differences and exclusions on each valid path.
   Challenge a claim about a transaction price even if every parent has
   activity. If several formulas match, show the alternatives and limits.
4. Use verified SQL operations as evidence of scale, including fractions,
   percentages and monetary deductions. Do not infer direction of inventory,
   tax treatment, rounding or currency from a field name or range alone.
   Show competing interpretations for owner review when needed.
5. Update [drafting and review](../../../py_ontology/documentation/review.py)
   and [claim checks](../../../py_ontology/documentation/grounding.py)
   together. Require references for the quantity, unit and record role.
   Keep exact computed facts in a separate evidence panel. Prevent a rewrite
   from losing a supported distinction. Retry a failed check within budget,
   then leave an explicit gap. Version the new prompts and evidence format.
6. Filter nested evidence recursively before storage. Limit each model
   request to relevant entries and their dependencies. Track usage across
   author, reviewer, retries, cancellations and resume. Preserve the
   [model budget](README.md#model-budget) and show partial results if exhausted.

**Verify.** Extend the rules, quantities, grounding and reviewer tests under
[dev_tools/tests](../../../dev_tools/tests/). Include a decimal fraction,
a percentage expressed in points, a flat charge, mixed currencies, varying
pack sizes, equal and unequal prices, a zero denominator, incomplete rows
and tied totals. Challenge both drafts and reviewer replacements.

## Phase 5. Generate and approve linked concepts

**Outcome.** Owners can review one business definition across related
tables and views while keeping each field's own meaning.

1. Implement the [concept workflow](README.md#linked-business-concepts)
   with source-scoped identities, immutable revisions, typed links, evidence
   references and an approved revision pointer. Keep these independent of
   disposable table batches and compiler-generated terms. Add an additive
   migration with [packaged SQLite history](../../../auto_ontology/dal/local_migrations.py).
2. Generate candidates from checked paths and view dependencies. Use a
   small number of related candidates per review call. Reuse supporting
   facts from earlier stages. Detect duplicate concepts on refresh using
   source IDs, role and dependencies. Never merge by label alone.
3. Expose list, detail, decision and history operations through FastAPI.
   Keep a revision check on edits, rejection and restore. Preserve prior
   approvals when a new draft is rejected. Revalidate the entire dependency
   set when a field, source policy or linked concept changes.
4. Add search, status filters, field navigation and an evidence comparison
   to the packaged UI. Make local edits and link removals visible before
   the owner approves. Reuse existing access checks and decision history
   conventions. Keep glossary approval separate from relationship approval.

**Verify.** Use [local storage and access tests](../../../auto_ontology/dal/tests/local/),
FastAPI tests and browser tests. Exercise a fresh installation and an
upgrade containing existing approvals. Race two editors. Remove viewer
access and check counts as well as content. Reject a proposed change, restart,
restore and verify the approved version and local descriptions independently.

## Phase 6. Preserve structure through native and Ossie export

**Outcome.** A download contains the eligible structure or the owner sees
a blocking error. Known limits on glossary links and object mappings are
visible before download.

1. Build one versioned manifest in the [documentation exporter](../../../py_ontology/documentation/export.py)
   from the permitted catalog before format conversion. Include objects,
   fields, descriptions, ordered keys, whole directed relationships, approved
   concepts and the source revision. Keep declarations distinct from checked
   semantic links. Deduplicate identical links. Respect disabled, rejected
   and restricted links. A format limitation cannot redefine eligibility.
2. Build one physical dataset per eligible object for this export. Add
   export-only datasets for unrepresented bridges. Project terms spanning
   several tables without dropping a table or copying one definition over
   unrelated fields. Keep existing full-model interchange behavior separate.
3. Track every alias back to its source ID. Escape each identifier component
   at the format boundary, including field expressions, key references and
   both sides of relationships. Resolve collisions deterministically. Keep
   the native glossary extension and the existing three-file ZIP contract
   described in the [export policy](README.md#export-policy).
4. Read the serialized artifact back and compare it with the manifest.
   Resolve all field references. Enforce the same preflight and download
   policy against the same revision. Return a structured issue list with
   severity, destination, affected visible objects, reason and remedy.
   Keep the existing warning text for older callers. A stale request must
   refresh preflight. A blocked request must return no file bytes.
5. Show warnings and blocking errors separately in the UI. Offer valid
   alternatives. On documentation import use merge-only handling. Verify
   the marker, version, paths and content before accepting a concept as a
   local draft. Missing or tampered metadata must never trigger replacement.

**Verify.** Update the [existing loss-warning test](../../../auto_ontology/dal/tests/local/test_documentation.py).
Test a keyless view, composite and parallel keys, an empty bridge, a field
with a dot or embedded quote, and names colliding after normalization.
Deliberately remove a field, split a composite relationship and invert
an endpoint. Verify the API blocks each failure even without preflight.
Check package reimport, standard Ossie content and offline conversion separately.

## Phase 7. Start documentation automatically

**Outcome.** Saving a supported connection is sufficient. An owner can
query the indexed source while dictionary and concept work continues.

1. Apply the [onboarding decisions](README.md#what-happens-when-an-owner-connects-a-database)
   to the UI, FastAPI and startup-managed sources. Resolve a new source's
   default before creating the worker snapshot. Preserve explicit choices
   on upgrade. Surface disabled prerequisites and unsupported engines.
2. Separate the [coordinator's](../../../py_ontology/_jobs.py) catalog and
   documentation progress. In the [worker](../../../py_ontology/_worker.py),
   compile, build the index, verify it, then draft. Only publish query
   readiness for that indexed revision. Never let a draft failure mark a
   usable catalog failed. Stop obsolete writers before source changes.
3. Deduplicate jobs by source, generation, policy and evidence revision.
   Keep the existing worker cap. Resume interrupted work from checkpoints.
   A manual refresh creates a new revision. Disabling the pass must not
   cancel ingestion. Reindex only when the searchable catalog changes.
4. Expose progress, skipped stages, last successful revision and retry in
   [Readiness](../../../frontend/standalone/Readiness.tsx) and Documentation.
   Make consent visible before first use. Clear prior example consent on
   identity changes. Explain the separate controls for ingestion and chat.

**Verify.** Extend [job tests](../../../dev_tools/tests/test_local_jobs.py)
and [pipeline tests](../../../dev_tools/tests/test_documentation_pipeline.py).
Hold a draft on the same source and verify an actual query works. Repeat
through cancellation, restart, manual refresh and a second source warming.
Check that an explicit opt-out survives and a deleted connection cannot
pass consent to its replacement.

## Phase 8. Verify the distribution and measure the result

**Outcome.** Install the exact candidate a user would receive, then give
reviewers a reproducible comparison and a list of remaining gaps.

1. Run the scoped Python, UI, authorization, migration, export and packaging
   suites. Regenerate the standalone API specification and update the
   [administrator guide](../py-ontology/local-api.md). Include the new default,
   consent, approval, stale data, recovery and export troubleshooting.
2. Build the wheel and source distribution from a clean revision using the
   [release tooling](../../../dev_tools/release_candidate.py) in offline
   validation mode. Audit the compiled UI and matching source tarball with
   the [UI build](../../../dev_tools/build_ui.py). Run the [installed wheel
   checks](../../../dev_tools/check_wheel.py) outside the checkout. Verify
   startup without Node.js, containers or external database infrastructure.
3. Run the [paired Qwen study](benchmark.md) on the control and candidate
   wheels. Use a browser on the candidate to verify connection,
   generation, approval, warnings, download and restart. Run the offline
   converter directly on the shipped semantic model.
4. Record each failed check, affected version and reproduction steps.
   If the candidate changes, preserve the old run and assign a new wheel
   hash and study ID. Keep results tied to the exact artifact measured.

**Recovery.** Back up the instance before testing an upgrade. Exercise
restore with the matching prior wheel and backup. A feature rollback can
disable drafting while retaining decisions. Do not use an older binary
against a newer application schema unless compatibility is verified.
No PyPI upload or live Snowflake deployment is part of this comparison.
