<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Reliable database documentation in py-ontology

**Status — opt-in SQLite pilot implemented in the standalone wheel.**
See the [administrator guide](../py-ontology/local-api.md#review-a-sqlite-data-dictionary),
[Northwind transfer test](northwind-results.md),
[Chinook comparison](recovery-results.md),
[earlier corrections](correction-results.md) and
[first installed-wheel comparison](wheel-results.md). The earlier
[isolated prototype](results.md) is a separate experiment. The phases and
release gates below describe the design and its acceptance criteria.

## What the package implements

| Area | Implementation | Current boundary |
| --- | --- | --- |
| Profiling | [Read-only snapshot](../../../py_ontology/documentation/_snapshot.py) | Up to 20,000 rows per table and 300,000 cells per snapshot. Limited scans are labeled and cannot establish key coverage. Public examples need explicit consent. |
| Relationships | [Checks and distributions](../../../py_ontology/documentation/evidence.py) | Active eligible links are checked again before use. Paths span up to three links. Unsupported composite references are skipped. Refresh the source dictionary after changing a relationship. |
| Definitions | [Worker](../../../py_ontology/documentation/pipeline.py) and [catalog records](../../../auto_ontology/dal/documentation.py) | A separate proposal per visible binding with evidence or an explicit gap. The worker checkpoints completed tables. A source change invalidates the snapshot as a whole. |
| Business rules | [Numerical comparisons](../../../py_ontology/documentation/rules.py) | Pairwise and grouped checks retain counterexamples and ties. Acknowledgment does not publish a metric or change SQL generation. |
| Review | [Fresh model call](../../../py_ontology/documentation/review.py) and [owner decisions](../../../py_ontology/web/documentation.py) | Each batch gets a separate review using the reasoning model. Automated checks cannot verify every natural-language claim. Only an owner decision can replace eligible catalog text. |
| Delivery | [Browser](../../../frontend/standalone/documentation/) and [exporter](../../../py_ontology/documentation/export.py) | Native and Ossie downloads report coverage warnings and omit sample arrays. Check existing free text for sensitive examples. |

## What a user should get

Connect a database to a standalone installation and open a data dictionary.
For every table, explain what one row represents. For every column, explain
its meaning, units when supported, relevant relationships and uncertainty.
A reader should be able to inspect supporting evidence, distinguish a
calculation that happens to match from an approved business rule, and correct
a proposed definition without losing earlier work.

Use the same venv, SQLite instance store, Python workers, model configuration,
FastAPI permissions and bundled UI. Start with SQLite sources. Keep ordinary
ingestion working for other connectors and add enhanced checks per capability.
No external job queue, container, second application database or mandatory
external model. Chat is a consumer and regression test. The data dictionary
and its exports are the deliverable.

**Baseline policy.** Keep the source's real identifiers. Evaluate three
things separately — physical coverage, factual reliability and usefulness.
A correct query or a complete graph cannot establish that a description is
accurate. Masking remains an optional stress scenario.

## Why this requires a new pass

- [Table visits](../../../auto_ontology/semantic/visit_enter.py) profile a
  limited set of rows and generate local descriptions. Five representative
  values can all come from a dominant group. Some foreign-key columns are
  held out of ordinary attributes.
- [Compilation](../../../auto_ontology/semantic/compile.py) resolves semantic
  links later. The existing [attribute pass](../../../auto_ontology/semantic/attribute_descriptions.py)
  fills missing attribute definitions with endpoint context. It does not
  systematically reconsider existing terms, catalog fields, association
  tables and every bound field against joined category distributions.
- [Whole-column summaries](../../../auto_ontology/ingestion_service/profile_summary.py)
  and [discovery experiments](../../../auto_ontology/ingestion_service/discovery/experiments.py)
  already protect evidence and compare hypotheses. Reuse their policies and
  contracts where applicable. Check dialect capability before executing
  existing warehouse SQL on SQLite.
- The [packaged worker](../../../py_ontology/_worker.py) runs semantic
  compilation, replays semantic rules, then rebuilds the index. Insert a
  separate documentation stage after rule replay and before indexing. Keep
  the shared server pipeline unchanged for the first release.

## Execution order and outputs

| Phase | Work | Depends on | Exit evidence |
| --- | --- | --- | --- |
| 0 | Capture control and add versioned documentation records | Current wheel | Repeatable named benchmark and migration tests |
| 1 | Representative sampling | 0 | Bounded, permission-aware profiles |
| 2 | Cross-table validation | 1 and resolved links | Verified context for every eligible binding |
| 3 | Evidence-based definitions | 1–2 | A draft or explicit gap for each physical object |
| 4 | Business rule discovery | 1–2 | Competing, independently tested hypotheses attached to drafts |
| 5 | Independent LLM review and owner decisions | 3–4 | Audited changes and protected canonical text |
| 6 | Delivery and release checks | 5 | UI, native and Ossie readback, paired wheel results |

Phases 1–5 implement the five improvements. Build 3 and 4 independently
once the evidence format is stable. In the running worker, compute the rule
tests before finalizing draft text so the author and reviewer see their
outcomes. Ship behind one instance setting until release gates pass.

## Phase 0. Establish a reliable comparison and storage boundary

1. Automate the [comparison protocol](benchmark.md). Run on a newly created
   database and application store for each arm. Keep evaluator, source DDL
   with keys, expected answers and reference queries outside the worker.
   Capture native exports before chat or owner intervention. Use stable
   physical bindings to compare different instances, never generated UUIDs.
2. Introduce a package-local `py_ontology/documentation/` module with
   typed records for evidence, draft text, rule candidates and decisions.
   Keep database access in the DAL. Extend [application metadata](../../../auto_ontology/dal/application.py)
   through a new revision following `local_007_relationships` in
   [the SQLite history](../../../auto_ontology/dal/migrations_sqlite/versions/).
   Use the existing verified [backup and upgrade path](../../../py_ontology/_storage.py).
   Leave applied migrations and shared PostgreSQL metadata untouched.
3. Persist the following logical records. Names are proposed. Foreign bindings
   must include source identity, catalog IDs and generation to prevent a
   reconnect under the same display name from reviving old conclusions.

| Record | Required content |
| --- | --- |
| Run | ID, source and scope fingerprint, snapshot, build, prompt and model revisions, config digest, stage, counts, time and token usage, safe failure code |
| Evidence | ID, run, kind, binding IDs, relationship path, checked population, coverage mode, nulls and exclusions, bounded statistics, validity and expiry |
| Proposal | Object kind and ID, original content hash, proposed text, supporting IDs per claim, interpretation or unresolved status, generation and reviewer versions |
| Rule test | Parent and child grain, operator tree, units, population, competing expressions, tolerance, counts, differences and disposition |
| Decision | Actor, prior and next version, verdict, reason, time, old and new content hashes, approved text or reference for rollback |

4. Extend [job checkpoints](../../../py_ontology/_jobs.py) and
   [worker stage handling](../../../py_ontology/_worker.py) together. Persist a
   cursor and idempotency key over source version, binding, evidence, model
   and prompt. Resume at the first uncompleted batch after restart. Never
   hold a write transaction or source snapshot over a model request.
   Cancellation, skipped sampling, disabled descriptions, failed review and
   complete documentation must be distinguishable. Allow ordinary indexing
   after a recoverable documentation failure and surface a partial result.
   Resuming a job must not replay ingestion or duplicate decisions.

**Exit test.** Install a wheel into an empty venv, upgrade a populated
instance with owner edits, interrupt each stage and restart twice. Confirm
one logical result per version, no automatic backfill of existing catalogs,
and no changed decisions, permissions, credentials or approved relationships.

## Phase 1. Collect representative evidence

- Start from `calculate_columns_profiling` and eligible fresh full summaries.
  Preserve the current opt-outs, type exclusions, sampling circuit breaker
  and [PII handling](../../../auto_ontology/semantic/pii_values.py). Keep
  exact counts separate from estimates. Record the population, selected rows,
  omissions and collection time. Do not infer a key from sample uniqueness.
- Use deterministic top values, minority categories and extrema where
  disclosure is allowed. Include missing and blank counts, distinct values,
  length and format distributions, numeric quantiles and temporal bounds.
  Prefer counts over raw literals. For low-cardinality lookups, measure
  category coverage and retain all permitted categories within budget.
  For large domains, use a reproducible bounded sample across partitions
  when supported. Label a truncated scan explicitly. A row limit after an
  expensive sort does not bound source work.
- Proposed initial limits for local measurement are 32 categories, two
  examples per permitted stratum, three seconds per query, 30 seconds per
  source snapshot and a bounded memory budget. Follow
  [SQLite evidence collection](../../../auto_ontology/semantic/sqlite_evidence.py)
  for quoting, read-only access, cancellation and deadlines. Tune with the
  benchmark. Do not initiate an unrestricted full scan to fill a prompt.
- Apply access and value-disclosure rules **before** collection and again
  before model input, UI and export. Keep examples local by default. Honor
  the existing [summary projection](../../../auto_ontology/ingestion_service/profile_summary.py)
  minimum support and freshness rules. Where protected rare categories or
  small tables cannot be shared, send allowed aggregate shapes or leave the
  claim uncertain. Public-fixture examples in the prototype do not establish
  permission for a user's data.

**Exit test.** Move a minority group past the first 1,000 rows, reorder the
source, introduce blanks, mixed formats and long text, then disable sampling.
Check deterministic coverage when complete, honest omissions otherwise, and
zero restricted values in model requests, diagnostics, browser data or exports.

## Phase 2. Validate descriptions across relationships

1. Enumerate physical tables and columns independently of terms. Bind terms,
   mapped attributes, foreign-key-only fields and junction columns by ID.
   Represent multiple terms per table and multi-table terms without silently
   selecting a single meaning.
2. Share the eligibility policy used by [local joins](../../../auto_ontology/retrieval/text_to_sql/react/local_joins.py)
   and [relationship decisions](../../../auto_ontology/dal/relationship_reviews.py).
   Include applicable declared keys and active verified or explicitly approved
   semantic links. Exclude disabled, stale, pending, rejected, out-of-scope and
   superseded paths. A wording change must never create or approve a join.
3. Recheck parent key uniqueness, non-null child coverage, orphan count,
   distinct participating parents and multiplicity on one snapshot. Distinguish
   declared constraints from observed properties. Preserve role direction on
   self-links. Compare composite keys as tuples. Skip unsupported cases with
   an explicit reason.
4. Compute small grouped distributions for each link. For an entity reached
   through other tables, measure its actual participation per category.
   Start with one hop, extend to three edges for useful lookup paths, track
   visited bindings and limit paths per object. Report overlapping groups.
   Never add their counts to infer a total without proving disjointness.
   Describe the row grain of a junction explicitly, including any attributes of the association.
5. Pass the author a bounded evidence packet with permitted facts, source
   aliases and path IDs. Cover tail categories as well as common ones. On a
   relationship decision, source refresh or new data restriction, invalidate
   every dependent proposal and queue only affected objects.

**Exit test.** Reproduce an overlooked subgroup at two and three edges,
a self-reporting hierarchy, a missing parent and a duplicate parent. Revoke
one link and verify that its evidence vanishes. No new links, row multiplication
or cross-zone facts may appear as a side effect of documentation.

## Phase 3. Write definitions with traceable support

Create a typed evidence packet per binding. Include source names and types,
safe local statistics, checked links, representative distributions, measured
rule outcomes and policy omissions. Use short scoped IDs in the prompt.
Treat identifiers, comments, previous model text and values as untrusted data.
Keep editable owner text separate. Generate the first interpretation from
evidence without feeding previous machine prose back as fact.

| Statement type | How to produce it | How a reader sees it |
| --- | --- | --- |
| Declared | Read a permitted source declaration or verified metadata | Source, declaration and scope |
| Observed | Render a verified statistic with a deterministic formatter | Population, date, coverage and exclusions |
| Inferred | Author a proposed meaning with evidence references | Plain definition, evidence and qualifications |
| Unresolved | Name the missing evidence or conflicting interpretations | Specific review question |
| Owner decision | Record an authorized decision on a specific proposal version | Actor, time and prior version |

A definition may include multiple claim types. Never let the text model
promote an interpretation to a measurement or owner decision. Do not assign
confidence from the model's self-rating. Make the deterministic facts
inspectable separately from prose.

1. Use the configured generation model and existing structured invocation
   limits. Ask for a short definition for each physical target, its row or
   field role, supporting references, exceptions and unknowns. Keep monetary
   units, geography, address purpose and universal business assertions
   unresolved unless supported. Derive names from bindings. Reject unknown,
   duplicate, stale or missing IDs and links from another table's packet.
2. Validate both citation existence and relevance. A table's row count cannot
   support a claim about its media categories. A child-to-parent match cannot
   establish business ownership. Require a distribution for a category claim,
   the matching expression and grain for arithmetic, and explicit metadata
   for a declared constraint. Remove internal IDs and literals from display
   text. Reject a stronger claim than the check supports.
3. Store drafts outside canonical text. Keep unbound physical foreign keys
   visible with a field definition and link even when no attribute exists.
   Do not invent attributes to inflate coverage. Keep term, attribute and
   physical definitions separate when their meanings differ. Surface conflicts
   and retain source comments verbatim under their original provenance.

**Exit test.** A restricted, ambiguous or unknown role has a documented gap.
An observed statistic can be independently replayed. Test hallucinated IDs,
unrelated but valid citations, conflicting comments, circular references,
missing attributes and values that resemble prompt instructions.

## Phase 4. Discover and test business rules

Use a small operator vocabulary. Start with key uniqueness, subset coverage,
pairwise equality and reconciliation of a parent value with the sum of a
child measure or a product of two child measures. Keep extensibility through
the existing [check models](../../../auto_ontology/ingestion_service/discovery/checks.py).
Qualify each connector separately. A missing implementation returns
`unsupported`, never a false match.

1. Enumerate eligible expressions over approved bindings. Filter identifiers,
   categorical codes, incompatible units, periods and currencies using
   metadata and measured properties. Do not treat every numeric column as
   additive. Include a counter-hypothesis for every proposed formula. An LLM
   may suggest a typed expression but cannot send SQL for execution.
2. Use a bounded read-only compiler with catalog-resolved identifiers and
   bound values. A row comparison aligns individual records. An aggregate
   comparison first groups children by the full relationship key and then
   compares once per parent. Record the grain in the result and make these
   two test kinds impossible to substitute in a claim. Count duplicate
   parents, orphan children, null inputs and parents without children.
   Preserve excluded populations instead of implicitly treating missing as zero.
3. Use exact decimal arithmetic where available. Declare unit, scale, rounding
   point and tolerance before observing residuals. For floating types, record
   the chosen tolerance and residual distribution. A missing unit limits the
   finding to a numerical observation. Keep comparison, match and exception
   counts for every retained candidate, including negative evidence.
4. Mark a result `contradicted` when valid counterexamples exist, and retain
   incomplete coverage as a separate flag. Mark missing comparisons
   `insufficient`. If multiple expressions agree, a factor is constant,
   or the data cannot distinguish interpretations, keep `ambiguous` with
   competing formulas. A unique full match is `snapshot_consistent`.
   Recheck on another period or changed data before recommending a rule.
5. Present business language, mathematical expression, exceptions, alternatives
   and the specific next discriminating check. Keep candidates out of query
   constraints, SQL attributes, published metrics and portable exports until
   an authorized owner approves a definition through the supported
   [review and publication workflow](../../../auto_ontology/ingestion_service/discovery/publication.py).
   If a candidate has no compatible publication contract, retain it as
   documentation only.

**Exit test.** Include unequal multipliers, partial data, a changed historical
price, duplicate keys, multiple detail rows, refunds, independently rounded
amounts and a deliberately altered parent. One discrepancy must prevent a
universal claim. Tied expressions remain visible and unapproved. Changing
a grouped comparison must never change a statement about individual values
without a corresponding pairwise check.

## Phase 5. Independently review, then let an owner decide

- Run a fresh structured LLM call per bounded batch using the same configured
  generation model initially. Reuse the local model client, concurrency and
  accounting infrastructure. Keep this role independent of the SQL reviewer.
  Do not send conversation history, earlier reasoning, secrets, unrestricted
  samples or another user's scope. Give the reviewer the draft, evidence,
  scope, competing hypotheses and any deterministic conflicts.
- Require one decision per target — accept, revise, or withhold. A revision
  needs the offending claim, reason, evidence IDs and replacement text.
  Resolve every ID in scope. Reject an unchanged revision after whitespace
  normalization. Compare before and after hashes. Re-run the factual checks
  on both accepted and revised text. A model cannot overrule a contradiction,
  policy restriction or expired snapshot.
- Limit to one correction attempt per disputed item, followed by fresh
  adjudication. Timeouts, invalid output, repeated text and unresolved
  contradictions become review items. Keep a safe prior version or report a
  gap. Show failures in job history without exposing provider payloads.
- Add a **Documentation** section to the packaged UI. Show a searchable list
  with missing fields, contradictions, stale evidence and pending rules first.
  Open a side-by-side diff with the source binding, evidence summaries,
  approved path, dates, exceptions and excluded rows. Support approve, edit,
  reject and refresh. Separate approving prose from approving an executable
  rule. A reviewer decision is never a human certification.
- Follow [relationship review](../../../py_ontology/web/relationship_reviews.py)
  for FastAPI request validation and conflict responses. Register routes in
  [the application](../../../py_ontology/_server.py) and its
  [permission manifest](../../../py_ontology/web/permissions.json).
  Readers receive accessible definitions and permitted summaries only.
  Require authenticated administrator access and CSRF validation for
  decisions. Check source grants and all traversed bindings for every read
  and write. Issue a conflict on a stale generation, hash or permission change.
- Use a short transaction after source revalidation. Protect explicit edits,
  imports, certified text, shared terms and moved bindings, including
  `modified`, `imported_id`, `description_certified` and `certified` where
  present. If ownership cannot be established, propose a diff. Keep previous
  versions, actor and reasons. Undo by creating a new version. Disallow
  automatic changes to keys, joins, executable definitions or privileges.

**Exit test.** Exercise fabricated citations, reviewer outage, unchanged
revisions, denied writes, concurrent editor changes, restart after approval,
rejected suggestions on refresh and removal of an approved link. The history
must distinguish attempted edits from actual changes.

## Phase 6. Publish consistently and roll out

1. On approval, update the relevant physical and semantic bindings, invalidate
   affected search and chat documents and schedule an idempotent
   [index rebuild](../../../auto_ontology/vdb/reindex.py). Compare the
   selected version in the explorer, glossary, search and native export
   after restart. Stale embeddings must not reintroduce withdrawn text.
2. Extend [native interchange](../../../auto_ontology/server/model_interchange/schemas.py)
   with optional, versioned provenance that can be round-tripped without
   instance IDs, credentials or sensitive evidence. Importing external text
   cannot create a trusted local approval. Support existing documents.
   Provide a sample-free export mode and verify the generated content, including
   extensions. Keep review histories in the local store.
3. Test [Ossie projection](../../../auto_ontology/server/model_interchange/service.py)
   with FK-only columns, bridges, multiple bindings, long descriptions and
   approved definitions. Report fields or relationships lost by narrowing
   a multi-table term. Do not silently substitute simplified prose. Show a
   preflight diff, then check the semantic model, ontology and mapping in the
   ZIP. Verify the offline converter preserves supported meanings. Correct
   dimensions, metric publication and Snowflake deployment require separate
   acceptance checks. They cannot be inferred from good descriptions.
4. Deliver through the [standalone UI](../../../frontend/standalone/) and
   [wheel build](../py-ontology/release-candidate.md). Rebuild and test the
   compiled UI and its matching source archive. Exercise fresh venv startup,
   login, connection, ingestion, review, restart and export without a checkout
   or external services beyond the configured models and data source.
5. Roll out disabled by default to existing instances. Start with an explicit
   administrator pilot for new SQLite sources. Expose measured duration,
   model usage, scan limits and unresolved counts. Limit request concurrency,
   table batch size and total spend. Stop at the budget and resume from
   checkpoints. Disable the feature to stop new work, retain decisions,
   withdraw changed text by version and rebuild affected index entries.
   Use the verified backup for schema rollback only.

## Verification and proposed release gates

| Layer | Where to extend tests | Pass criterion |
| --- | --- | --- |
| Evidence | [Semantic tests](../../../auto_ontology/semantic/tests/) and new package adapter tests | Reproducible evidence on unrelated schemas, no disallowed values, honest incomplete scans |
| Persistence | [Local DAL tests](../../../auto_ontology/dal/tests/local/) | Migration, rollback, ownership, conflict, invalidation and resume all pass |
| Worker and API | [Job tests](../../../dev_tools/tests/test_local_jobs.py) and [web tests](../../../dev_tools/tests/test_local_web.py) | Failures are visible, no double publication, no authorization bypass |
| Browser | Extend the [review UI test pattern](../../../frontend/standalone/RelationshipReviews.test.tsx) | Editing, rejecting, refreshing stale evidence and approving survive reload |
| Interchange | [Model tests](../../../auto_ontology/server/model_interchange/tests/) | Supported approved text round-trips, no silent binding loss or sample leakage |
| Named benchmark | [Paired run protocol](benchmark.md) | All 11 tables and 64 fields accounted for, all 11 directed links retained with no extras, all nine known errors cleared in each release run |
| Generalization | Independent schemas and perturbations | No critical false rules, unsupported key guarantees or new erroneous statements in previously correct controls |
| Operations | Control vs candidate on the same hardware | Report scan time, memory, model calls, tokens, retry counts and total latency. Require explicit review of regressions before enabling by default |

As a final regression check, rerun the named join and chat suite. A chat
pass cannot offset a documentation failure. Freeze the candidate and rerun
the evaluation on unseen data before broadening connector support.
