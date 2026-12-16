<!--
SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Implement full-table profiling and business rule discovery

*Phases 1–6A implemented · Phase 7 planned · [Architecture](architecture.md) · [Design choices](design-choices.md)*

Give analysts exact counts of NULLs, blanks and repeated values, plus useful
statistics for numeric and other columns. Then test what the records mean.
Can a join duplicate revenue? Did an amount change definition? Can two
explanations fit the same records? Show reviewers the supporting evidence,
counterexamples and limits before a rule can influence future answers.

Deliver the phases in order. Each phase builds on the preceding acceptance
tests. Phases 1–3 measure data. Phases 4A–4G test business interpretations.
Deterministic checks work without an LLM. Phase 4F adds optional model
proposals. Phase 5 adds optional semantic reuse and governed calculations.
Phase 6 adds the dashboard and authenticated operations. [Phase 6A](#phase-6a-semantic-integration-and-sql-enforcement)
applies reviewed constraints to ordinary generated SQL before [Phase 7](#phase-7-benchmark-monitor-and-expand)
evaluates the results and adds monitoring and scheduling.

Use PostgreSQL for the application, Chinook for fast regression checks and
SQLTerrain 1.2.0 for semantic discovery. Use SQLite only to verify benchmark
results independently. Start with the SQLTerrain
[analyst guide](https://github.com/shamitv/SQLTerrain/blob/13ba4446c352c5caf54ef79e0ca3438047f1347d/contract/v1.2/analyst/README.md)
and [logical catalog](https://github.com/shamitv/SQLTerrain/blob/13ba4446c352c5caf54ef79e0ca3438047f1347d/contract/v1.2/analyst/catalog.json).
Keep benchmark solutions and scoring inputs outside the application.

## Phase 1. Build the profiling worker and catalog

**Available internally.** The [worker](../../../auto_ontology/ingestion_service/profiling.py)
counts rows on explicitly selected PostgreSQL base tables. It runs independently
of semantic compilation. There is no schedule, public endpoint or dashboard in
this phase. Column metrics start in Phase 2.

1. Add the [profile records](architecture.md#catalog-and-job-lifecycle) to
   the backend catalog with an additive Alembic migration. Record run status,
   selected tables, row coverage, snapshot time and metric version. Leave the
   existing sample and ontology fields intact.
2. Implement an independent job in the ingestion service. Start with an
   internal entry point that accepts catalog IDs and a mode, so integration
   tests can submit jobs before the UI exists. Do not schedule scans yet.
3. Resolve and validate the connection, schema, table and PII exclusions.
   Implement [read-only execution and limits](design-choices.md#coverage-and-cost)
   in the PostgreSQL adapter. Start with row counts. Persist each successful
   table atomically and record skipped, failed and cancelled work separately.
4. Preserve [ordered constraints and provenance](design-choices.md#source-metadata-and-identity)
   alongside existing column edges. Capture approved source descriptions,
   units, time zones and key roles. Provide a shared snapshot for all tables
   in one comparison, including its controls.

**Acceptance.** Migrate both an empty catalog and a populated one. Run a
full scan of all 11 Chinook tables as the read-only source role. Verify
3,503 tracks and 412 invoices. Repeat the scan with semantic compilation
disabled and with existing terms present. Both runs should complete without
changing terms, sample fields or source rows. A sampled track scan must label
its 1,000 rows as a sample. Load the SQLTerrain catalog and verify 201
relations, 895 columns, 51 composite primary keys and 53 composite foreign
keys among 269 declared foreign keys. Compare the ordered members against
the catalog. Test two different constraints between the same pair of tables.

### Running the profiling worker

Apply `alembic upgrade head` to the backend catalog. Reingest PostgreSQL
metadata to populate ordered keys, declared types and source comments. The
migration leaves existing terms and column samples intact. Use the
[source assertion writer](../../../auto_ontology/catalog/store/provenance.py)
to bind approved documentation or inferences to a catalog table or column.
Supply the source, revision and explicit properties such as grain, units,
time zone or key role. Refreshing schema metadata preserves these assertions.

In the ingestion service environment, use catalog table IDs from one database
and identify the caller. This example requests full coverage.

```python
from auto_ontology.ingestion_service.profiling import (
    execute_profile, read_profiles, submit_profile,
)

run_id = submit_profile(table_ids, mode="full", requester=operator_id)
status = execute_profile(run_id)
profiles = read_profiles(run_id)
```

Omit `mode` for a sample of up to 1,000 rows. Each result includes its mode,
snapshot time and metric version. A busy database leaves the job queued.
Call `execute_profile(run_id)` again when the active run ends. Use
`cancel_profile(run_id)` to stop work. The worker can interrupt its own
active PostgreSQL query. A different process can request cancellation and
prevent publication of unfinished work. A lost worker's lease expires after
12 minutes. Submit a fresh job to retry a failed scan.

The [worker tests](../../../auto_ontology/ingestion_service/tests/test_profiling.py)
run with the normal PostgreSQL fixtures. For the [reference checks](../../../auto_ontology/ingestion_service/tests/verify_profiling_references.py), use
a separate migrated test catalog with neither source registered. Set
`PROFILE_TEST_CHINOOK_DSN` and `PROFILE_TEST_SQLTERRAIN_DSN` to SELECT-only
PostgreSQL URLs for Chinook and a static SQLTerrain 1.2 small warehouse. Set
`PROFILE_TEST_SQLTERRAIN_CATALOG` to the analyst `catalog.json` path. Run
`pytest auto_ontology/ingestion_service/tests/verify_profiling_references.py`.

## Phase 2. Measure completeness and cardinality

**Available internally.** Metric versions 2 and 3 include column counts. The
[PostgreSQL aggregates](../../../auto_ontology/connectors/postgres_profiling.py)
share one bounded sample or a full repeatable-read snapshot. Version 1
requests and history retain row counts only. Run a new profile for column
metrics.

1. Generate grouped aggregate SQL for the [missing-value and distinct-count
   rules](design-choices.md#how-to-count-missing-and-repeated-values).
   Keep NULL, empty, whitespace-only and populated counts separate. Compute
   percentages from the stored counts.
2. Count repeated occurrences per column and duplicate complete rows per
   table. Return a reason when exclusions or unsupported types prevent a
   complete-row comparison. Never infer exact uniqueness from the existing
   95% sample heuristic.
3. Separate observed counts from proposed meanings. Distinguish explicit
   sentinels and open intervals from unknown fields. Provide separate
   denominators for absent related rows and missing expected events when
   Phase 4 establishes the relationship and calendar.

**Acceptance.** Confirm the six-value example gives 50% missing and 80%
distinct among non-NULL values. Test empty tables, all-NULL columns, tabs,
line breaks, padded text and identical rows containing NULLs. Check that
one three-row duplicate group contributes two extra rows. Compare every
count against independent SQL over the same fixture. In SQLTerrain, locate
unknown discounts and unresolved imports. Count blank promotion fields and
explicit reports of no promotion separately. Verify that open interval ends
do not become automatic defects.

### Reading completeness results

`read_profiles(run_id)` returns the table's `row_count`, `duplicate_row_count`
and a `columns` list. Each column carries the measured counts and
[derived percentages](../../../auto_ontology/ingestion_service/completeness.py).
For example, `missing_percentage` uses all examined rows. The
`distinct_percentage` denominator excludes NULLs and includes blanks.
`repeated_count` counts copies after the first occurrence of each non-NULL
value. No uniqueness flags or existing samples are modified.

Check the column's `unavailable` map and the table's
`duplicate_unavailable_reason` before interpreting an absent measure.
Fixed-width character fields expose the combined blank count because
padding erases the difference between empty and whitespace-only input.
Restricting a column removes its historical counts and the table's
dependent duplicate counts. New profiles omit restricted fields.

Use `record_source_assertion` with a column ID, origin, source and revision
to attach `SourceProperties`. For example, the SQLTerrain analyst guide
supports `null_meaning="open_interval"` on `product_mapping.valid_to` and
`sentinel=TextSentinel(value="NONE", meaning="explicit_absence")` on
`store_sale_line_promotion.promotion_code`. The worker returns
`interpretations` separately from observed counts. A new text sentinel
requires another scan. A new interpretation of NULLs can use existing
counts. Conflicting interpretations retain their own origins and revisions.

`missing_populations` uses the observed field population for a blank code.
Counts of absent child rows and missing events stay unavailable until a
verified relationship or calendar supplies its own denominator in Phase 4.
The reference checks recompute all counts for 201 tables and 895 columns
using independent SQL, including a separate left join for absent promotion
records.

## Phase 3. Add distributions and type-specific statistics

**Available internally on PostgreSQL.** Apply the catalog migration with
`alembic upgrade head` and submit a new profile. Metric version 3 adds
[column statistics](../../../auto_ontology/connectors/postgres_statistics.py)
to both sampled and full scans. [Segments](../../../auto_ontology/connectors/postgres_segments.py)
are optional. Version 2 requests and results retain their original counts.

1. Implement the [per-type measures](design-choices.md#type-specific-statistics).
   Calculate the numeric aggregates and percentiles in SQL. Add histogram
   bins, text patterns, category frequencies and temporal coverage.
2. Preserve decimal totals and distinguish unavailable results from zero.
   Bound the size of stored distributions. Validate counts for every bin
   and keep category labels out of the profiling catalog.
3. Add [segmented profiles](design-choices.md#segments-and-time) by source,
   period, entity, location, channel, transaction type and business key.
   Separate currencies and units. Store population size and exclusions for
   every breakdown. Compare historical segments within one load.

**Acceptance.** Chinook invoice totals sum to **2,328.60**. For the values
`-2, 0, 2, 4, NULL`, expect four finite values, sum 4, mean and median 1,
population variance 5 and standard deviation √5. Compare floating-point
results within a relative or absolute tolerance of `1e-9`. Exercise constant
columns, non-finite numbers, mixed case, tied categories and dates across a
month boundary. Histogram counts must sum to the finite count. Include a
fixture where two sources change in opposite directions while the combined
average stays constant. The segmented results must expose both changes.

### Reading distributions

After `execute_profile` succeeds, inspect each column's `statistics` in
`read_profiles(run_id)`. Check `statistics.unavailable` and the numeric
summary's `unavailable_reason` before using an absent value.

- `numeric` includes finite and non-finite counts, sign counts, totals,
  population variance and standard deviation, continuous percentiles and a
  histogram. Parse decimal strings with `Decimal` to preserve precision.
  Each bin includes its lower bound. Only the last includes its upper bound.
- `text` measures character lengths and fixed patterns over non-NULL values.
  For fixed-width fields, PostgreSQL strips trailing spaces before analysis.
- `category` ranks up to 25 distinct non-NULL categories by count without
  storing labels. `largest_share` is a fraction. `percentages` uses 0–100.
  Above the limit the worker returns `category_limit`.
- `temporal` reports UTC instants or source-local dates and timestamps.
  It counts future values as of the scan and reports up to 25 gaps alongside
  the full gap count and number of unobserved days.

### Comparing segments within a scan

Use the [source assertion writer](../../../auto_ontology/catalog/store/provenance.py)
with `origin="approved_document"`, the column ID, source and revision.
For example, bind `SourceProperties(dimension_role="source")` to the source
column and `SourceProperties(dimension_role="period", date_role="trading")`
to the trading date. Bind any currency and unit columns explicitly, including
those with application-specific names. Inferred roles cannot authorize a
breakdown.

This example asks how the mean amount changed by source and trading month.
Use catalog IDs from the same table and a non-sensitive question reference.

```python
from auto_ontology.ingestion_service.profiling import (
    SegmentRequest, execute_profile, read_profiles, submit_profile,
)

request = SegmentRequest(
    table_id=table_id,
    measure_id=amount_id,
    dimension_ids=[source_id, trading_date_id],
    period_grain="month",
    question_ref="monthly-amount-by-source",
)
run_id = submit_profile(
    [table_id], requester=operator_id, mode="full", segments=[request]
)
if execute_profile(run_id) == "succeeded":
    segments = read_profiles(run_id)[0]["segments"]
```

Supply up to four `SegmentRequest` objects per table, each with one numeric
measure and up to nine dimensions. Each dimension gets a separate result.
Supplying `question_ref` adds the combined result. Approved currency and
unit columns partition every breakdown. Mixed or missing units suppress
overall numeric totals. No currency or unit conversion runs.

Each result records its time basis, population, included and excluded rows.
Missing, blank or non-finite dimension keys exclude a row. A NULL measure
still contributes to group size. Above 100 groups the worker reports
`group_limit` and omits the group list. Non-time group keys are anonymous
ranks within that breakdown. For daily, monthly or yearly periods,
`mean_change` is the current mean minus the mean for the preceding observed
period, identified by `previous_period_start`. The worker leaves gaps
unfilled. Phase 4 tests possible business explanations.

## Phase 4. Discover and test business rules

**Available internally on PostgreSQL.** Upgrade the catalog to
`ab4a5bbd7d92`. The [discovery worker](../../../auto_ontology/ingestion_service/discovery/worker.py)
uses successful, full version 3 table profiles from one run. A profile refresh
does not start discovery. New numeric profiles include a versioned outlier
count. Older profiles show `rescan_required` if that count is missing.

### Running discovery

Use the internal Python interface in the ingestion environment. Here
`profile_id` is the completed full profiling run ID.

```python
from auto_ontology.ingestion_service.discovery import (
    execute_discovery, read_findings, read_hypotheses, submit_discovery,
)

run_id = submit_discovery(profile_id, requester="analyst")
status = execute_discovery(run_id)
findings = read_findings(run_id)
hypotheses = read_hypotheses(run_id)
```

Omitting `checks` selects column quality, declared primary and foreign
keys within the selection, and candidate keys from documented roles.
Supply [typed checks](../../../auto_ontology/ingestion_service/discovery/checks.py)
to test a specific business question. Each table and column binding uses
its catalog ID. For example, given the corresponding IDs, test whether
the same customer number appears under different issuers.

```python
from auto_ontology.ingestion_service.discovery.checks import Key

account = Key(
    table=account_table_id,
    columns=[customer_number_id],
    qualifiers=[issuer_id],
    segments=[issuer_id],
    role="local_account",
)
run_id = submit_discovery(profile_id, requester="analyst", checks=[account])
execute_discovery(run_id)
evidence = read_findings(run_id)[0]["observations"]
```

| Check | Bindings and interpretation |
| --- | --- |
| `Quality`, `Key` | Classify measured columns and test nominated tuples, qualifiers and smaller controls. A candidate never changes the source constraint. |
| `Relationship`, `Overlap` | Pair ordered keys, child first. Supply a measure and unit for amount effects. Match payload columns in the same order to test feed overlap. |
| `History` | Include issuer and trading day in the shared grain. Compare original and adjusted amounts to an independent total after deductions. Read the last and first supporting dates as bounds. |
| `Effective`, `Calendar`, `Replay` | Bind an event and a version interval, documented active daily feed windows, or logical messages and arrival copies. |
| `Reconcile`, `Promotion`, `Inventory` | Compare independently aggregated measures, missing promotion populations or consecutive closes and signed movements. Bind the reporting dates to measure month shifts. |
| `Experiment` | Test ordered logical updates against independent receiving evidence. Identify completed and unresolved populations separately. Choose all eligible history or the target update month in UTC. |
| `Allocation` | Test two missing line discounts against a basket settlement and line capacities. Return distinct feasible allocations only when one qualifying basket has two solutions. |

The default experiment compares `sum` and `latest`. Set
`model_proposals=True` on submission to allow additional interpretations
from `sum`, `latest`, `first` and `maximum`. For a model-only experiment,
also specify `alternatives=[]`. The model receives eligible field summaries
and fixed bindings outside the source transaction. An unavailable model
leaves predefined checks usable. The application compiles the operations
and runs each alternative and its controls in the same read-only snapshot.
Inspect `outside_violations` before extending any rule to another issuer or
period. An ambiguous result can mean either missing evidence or a choice
of reporting policy. The limitation records which question remains open.

Discovery shares the profiling lease and cancellation mechanism. Call
`cancel_discovery(run_id)` to stop a run. The worker reserves up to 100
source statements per run including database identification, table checks
and all alternatives. A comparison has ten minutes and each statement has
at most 120 seconds. Inspect per-comparison status and failure categories
on a partial run. Submit a smaller selection for skipped work. The worker
stores every alternative and its verdict together or discards them all.

Use `review_hypothesis(hypothesis_id, reviewer=..., rationale=..., action=...)`
with `approve`, `reject` or `request_evidence`. Only a supported, current
version can be approved. Use `supersede` with the newer approved
`successor_id` for the same request. Earlier observations and decisions
remain attributable. A PII restriction removes affected comparisons and
their dependent hypotheses and decisions. Approval leaves the ontology
unchanged. For a reusable calculation, bind the definition **before** approval
as described in Phase 5.

### Verification

Run the [controlled PostgreSQL tests](../../../auto_ontology/ingestion_service/tests/test_discovery.py)
with the migrated test catalog. For the [warehouse tests](../../../auto_ontology/ingestion_service/tests/verify_discovery_references.py),
use the Phase 1 reference setup plus `PROFILE_TEST_PAIRED_DSN` pointing
to the other SQLTerrain 1.2 small PostgreSQL warehouse. Use a separate
catalog without either reference registered. For an independent check of
the final violation counts, set `PROFILE_TEST_SQLTERRAIN_SQLITE` and
`PROFILE_TEST_PAIRED_SQLITE` to the corresponding SQLite files. Only
the test evaluator opens those files, in read-only mode.

```sh
pytest -q auto_ontology/ingestion_service/tests/test_discovery.py
pytest -q auto_ontology/ingestion_service/tests/verify_discovery_references.py
```

The paired test uses the same request and fresh catalog entries. In the
two small warehouses, eight completed events in the target issuer and
month included four distinguishing observations. One warehouse supported
summing updates and the other supported taking the latest update.
Independent SQLite queries verified the two residual counts. The tests
use a structured model double. No external model service is required.

### Acceptance criteria

Start with [versioned checks](design-choices.md#from-observations-to-findings)
for categories, outliers and orphan records. Preserve thresholds and
denominators. Require full coverage for cross-table discovery. Respect
scope, PII exclusions and the switch that disables foreign key probes.
Run each subphase against controlled examples before using SQLTerrain.

### 4A. Identify composite business keys

Test complete keys, minimal qualifying tuples and simpler alternatives by
issuer and period. Distinguish identifiers for load records, local accounts,
business events and mapped entities. Retain evidence of collisions.

**Verify** that a duplicate or NULL invalidates a proposed unique key.
Detect the SQLTerrain customer-number collision and show that qualifying
the account by issuer prevents the join from merging unrelated histories.

### 4B. Measure join effects and overlapping feeds

Apply [grain and reconciliation checks](design-choices.md#grain-and-reconciliation)
in both directions. Measure one-to-one, one-to-many and many-to-many
matches, missing keys, lost amounts and amounts repeated by joins. Compare
raw joins with pre-aggregation at the parent grain. For overlapping feeds,
match issuing keys and check that business payloads agree before deduplication.

**Verify** split web shipments and regional feed overlap. Detect inflated
totals even when child coverage is complete. Test a conflicting payload and
refuse automatic deduplication. For synthetic child keys `1, 1, 2, 3, NULL`
and parent keys `1, 2`, expect one orphan and 75% coverage.

### 4C. Discover historical changes in meaning

Use Phase 3 segments and the Phase 4B aggregation primitives to compare
candidate formulas with independent measurements by source and period.
Find changes in which reading fits. Narrow candidate boundaries only when
distinguishing observations exist. Preserve intervals without evidence.

**Verify** the original till transition using independent settlement records
without providing a cutover date. Test the acquired source separately.
Include undiscounted controls where the competing formulas agree. Do not
assign a rule to another source solely because column names match.

### 4D. Check temporal relationships and missing events

Evaluate versions at the event instant. Check gaps, interval overlaps,
feed start dates and expected observations per active entity. Distinguish
local trading dates from UTC timestamps and posting periods. Identify
message replays using logical IDs and compare source order with arrival order.

**Verify** the loyalty boundary, late product mapping, missed nightly feed
and message replay. Test an exact interval boundary and an inactive feed.
An absent observation must remain distinct from a measured zero.

### 4E. Reconcile independent business processes

Generalize the preceding checks into reusable comparisons for merchandise,
supplier shipments, web fulfillment, inventory, returns and finance. Evaluate
each side at the same grain and in the same unit. Keep signed and absolute
errors and inspect unmatched populations before concluding that totals agree.

**Verify** the legacy promotion conventions by comparing observed discounts
across blank fields, explicit negatives, named promotions and absent child
rows. Check partial collections, stock issues, cross-channel returns, late
refunds and ledger postings. Show the effect of alternative reporting
periods. Test opposite journal errors that cancel in aggregate. Require
independent payment evidence before describing a posted refund as settled.

### 4F. Generate and test competing hypotheses

Accept predefined comparisons and opt-in LLM proposals using the same
[evaluation procedure](design-choices.md#evaluating-competing-interpretations).
Validate the proposed scope, formula, evidence and disproof test. Compile
bounded SQL from permitted operations. Keep the model outside the transaction.
Use informative completed events, agreement controls and out-of-scope
controls before applying a rule to an unresolved event.

**Verify** the paired shipment question in fresh catalogs with identical
analyst materials. Each interpretation must follow from its own receiving
history. Reject unsafe operations, unknown IDs and unauthorized inputs.
Test a timeout between alternatives. Incomplete tests cannot support a
winner. With model proposals disabled, predefined checks must still run.

### 4G. Preserve uncertainty and review history

Store observations, hypotheses, verdicts and reviewer decisions separately.
Retain competing readings and counterexamples. Distinguish questions with
multiple legitimate policies from questions where the source lost evidence.
Route unresolved cases to review with a statement of what can still be known.

**Verify** that the lost-allocation case yields a supported basket total
and two compatible allocations without claiming either as fact. Test
insufficient evidence, contradictory evidence, rejection, supersession and
a request for more evidence. Verify that old findings remain attributable.

**Acceptance.** Pass all seven checks above. Preserve the statistical
regression where a full scan of the integers 1 through 1,000 plus 1,000,000
finds one outlier and a fixed sample of the first 1,000 integers misses it.
No discovery run writes a source record or edits the ontology.

## Phase 5. Use profile evidence during semantic compilation

**Available on PostgreSQL.** Run `alembic upgrade head` on the application
catalog through `ee2414954a1f`. The two features default to off. Set each
independently in the [environment](../../../.env.example) or
[Helm values](../../../helm/auto-ontology/values.yaml) and restart the
affected services. Neither setting starts a scan.

| Feature | Environment | Helm |
| --- | --- | --- |
| Compiler evidence and term review | `ENABLE_PROFILE_SUMMARIES=true` | `enableProfileSummaries: true` |
| Governed chat routing | `ENABLE_GOVERNED_RULES=true` | `enableGovernedRules: true` |

### Inspect compiler evidence

[`read_profile_summary(table_id)`](../../../auto_ontology/ingestion_service/profile_summary.py)
selects the table's latest successful full version 3 profile from a successful
or partial run. The [privacy and freshness rules](design-choices.md#privacy-and-semantic-use)
require a snapshot less than 24 hours old, matching source, schema and PII
exclusions, and at least ten non-NULL values per eligible column.
[Key suggestions](../../../auto_ontology/semantic/fk_suggester.py) and
[column descriptions](../../../auto_ontology/semantic/deterministic.py) can use
coverage, snapshot time, the fraction of all rows missing and the distinct
ratio among non-NULL values when available. The compiler falls back to
existing metadata and samples when the summary is unavailable.

For an existing term, call
[`review_term_profiles(table_id, zone_ids=zone_ids)`](../../../auto_ontology/semantic/profile_review.py)
with the caller's authenticated zones, including an empty list when
appropriate. Reserve `None` for internal or administrator access. It returns
review questions for mapped columns and preserves edits, certification and
embeddings. No semantic reset is required.

### Review a definition

Use a current Phase 4 hypothesis and a term mapped to a participating table.
In the ingestion environment, inspect the [definition](../../../auto_ontology/ingestion_service/discovery/definitions.py)
and its [scope and competing evidence](architecture.md#governed-calculations-in-phase-5)
before recording the reviewer's decision. Keep issuer and month qualifiers
out of the question and aliases.

```python
from auto_ontology.ingestion_service.discovery import (
    propose_definition, read_definition, review_hypothesis,
)

definition_id = propose_definition(
    hypothesis_id, term_id=term_id, question=question, aliases=aliases,
)
proposal = read_definition(definition_id)

# Only after the reviewer accepts this exact contract and its evidence.
review_hypothesis(
    hypothesis_id, definition_id=definition_id, action="approve",
    reviewer=reviewer_id, rationale=rationale,
)
approved = read_definition(definition_id, approved=True)
```

Only a supported `Experiment` reading of `sum`, `latest`, `first` or `maximum`
can enter publication. A legacy approval lacks the exact definition binding.
Rerun discovery and review the new version. A sign or correlation alone
cannot establish policy. Chat asks for the reporting basis when several
are possible and explains when individual line allocations are unknowable.

### Publish and withdraw

Use an administrator session with `analysis:manage` through the
[Next.js gateway](../../../frontend/app/api/governed_definitions/publications/route.ts).
See the [OpenAPI specification](../../openapi/auto-ontology-api.json) for request
and receipt fields. The [publication workflow](../../../auto_ontology/ingestion_service/discovery/publication.py)
keeps approval, private verification and activation separate.

1. POST `definition_id` and `approved["definition_hash"]` as `definition_hash`
   to `/api/governed_definitions/publications`. Append the returned publication
   ID to this path for all subsequent operations. GET the receipt and compare
   the definition hash with the approved version.
2. POST the `verify` action. For a bounded window without a fixed observation
   month, include `month` as the first day of a complete UTC month (`YYYY-MM-01`).
   Check the fresh calculation and negative probe receipt. Status stays `staged`.
3. POST the `activate` action and GET the receipt again. Check for `verified`,
   matching hashes and a fresh answer in the intended source. Activation
   rejects overlapping rules for the same question or alias, issuer and source.
4. DELETE the publication to withdraw it. Confirm `revoked` and repeat the
   question. To restore a still-eligible prior version, stage it again,
   verify, activate and check readback. A stale version needs new evidence.

With governed chat enabled, use the exact reviewed question or one of up
to 16 aliases. Append qualifiers such as `for issuer ABC in 2025-01 UTC`
when needed. The [resolver](../../../auto_ontology/retrieval/text_to_sql/governed.py)
requires one applicable rule and source. It withholds the calculation for
an unavailable or ambiguous match, unreviewed modifiers or separately
supplied evidence. Unrelated questions follow ordinary retrieval. Disable
either flag independently to resume the previous behavior. Disabling routing
leaves publication records intact.

### Verify both warehouses

Use the Phase 4 scratch catalog setup with both read-only PostgreSQL URLs
and both SQLite paths. The [paired test](../../../auto_ontology/ingestion_service/tests/verify_publication_references.py)
checks the same fresh question against independent SQLite control scores,
keys and quantities. It also checks SQL, answer text and refusals before
activation, outside the approved month and after withdrawal.

```sh
pytest -q auto_ontology/ingestion_service/tests/verify_publication_references.py
```

**Acceptance.** Capture model inputs with a deterministic test double. Verify
a qualifying profile contributes its missingness and distinct ratio. Repeat
with missing, stale, sampled, restricted and incompatible profiles. Each
must leave the prior compilation path usable. Extend the [PII canary
tests](../../../auto_ontology/semantic/tests/test_pii_canaries.py) to cover
profile writes, findings, prompts, responses and logs. Confirm certified
descriptions and manually edited terms survive a refresh unchanged. Verify
that approval without publication, failed readback, changed scope and
supersession cannot promote a rule. Check positive and negative questions
against [SQL, rows and answer text](../../../skills/nvidia-ontology-query/references/query-validation.md).

## Phase 6. Expose the dashboard and authenticated APIs

**Available on demand.** Apply Alembic revision `25e8b78fb0f2` with
`alembic upgrade head` and run the updated API, ingestion service and
frontend against the same catalog. The [authenticated operations](architecture.md#authenticated-web-interface)
are included in the [generated OpenAPI specifications](../../openapi/README.md#regenerating).

1. In **Settings → Profiling & Discovery**, an administrator can enable manual
   profiling. Manual work and model proposals default to off. Summary reuse
   follows `ENABLE_PROFILE_SUMMARIES` until the first settings save. The
   saved switches are independent. A model proposal also requires an explicit
   request on the experiment.
2. Open **Data → table details → Table discovery → New scan**. Choose
   PostgreSQL base tables from one source. The default sample examines up
   to 1,000 rows per table. Full scans can read every row multiple times.
   Limits default to 120 seconds per statement, 600 seconds per table or
   comparison and 100 statements per discovery run. Operators can lower
   these limits for future runs. The worker claims one run per source at
   a time and rechecks authority and eligibility before execution.
3. Inspect per-table progress in **Run details** or cancel the run. Open
   a successful result directly or choose a dated snapshot in the
   [six dashboard views](architecture.md#discovery-dashboard). The latest
   full result stays selected by default even after a sample or failed refresh.
4. Choose **Run checks** on a full snapshot. Automatic checks examine
   quality, keys and joins. For a business rule experiment, scan the updates,
   receipts and status tables together. Match their ordered keys, identify
   independent controls and compare interpretations. The API accepts the
   additional [typed checks](../../../auto_ontology/ingestion_service/discovery/checks.py).
5. Use **Review Queue** to request evidence, reject a reading or preview a
   supported definition. Approval checks the evidence version and definition
   hash again and saves the binding and decision atomically. [Verification,
   activation and withdrawal](#publish-and-withdraw) remain separate.

To pause new work, switch off manual profiling. Queued work rechecks the
switch on dispatch. Cancel any active run or allow it to finish. Disable
summary reuse and proposals independently as needed. Completed snapshots
and previous decisions remain available subject to current access checks.

**Acceptance.** An administrator can start and cancel a run and inspect
per-table status. A viewer can read permitted results and receives HTTP 403
when attempting a scan or cancellation. Verify that an interrupted refresh
leaves the earlier result visible with its original timestamp. Test empty,
partial, failed and unsupported states, including keyboard access to the
underlying counts for each chart. Deny viewer review writes and stale
approval requests. Check that permissions apply to every contributing table
and that withheld information cannot be reconstructed from related views.

**Local verification.** Chromium exercised the production frontend, gateway,
API and ingestion worker against an isolated PostgreSQL catalog. Chinook
returned a sample of 1,000 tracks, a full count of 3,503 tracks and 412 invoices
totalling 2,328.60. Cancelling a blocked scan after reloading the page preserved
the previous timestamp. A two-table run with a forced timeout retained its
successful table. A viewer received 403 on scan, discovery, cancellation and
review writes. On the paired small SQLTerrain fixtures, both reviewed formulas
matched the independent SQLite checks. The first fixture had zero sum violations
and four latest-value violations. The second reversed those counts. Both
approvals remained unpublished.

## Phase 6A. Semantic integration and SQL enforcement

**Available for PostgreSQL, off by default.** Migrate the shared catalog
with `alembic upgrade head`. The merge revision `65b67e67d05e` includes both
semantic constraints (`5466c2f22017`) and catalog partition columns
(`16e650fb237e`). Deploy the API, ingestion service and frontend together.
Enable `ENABLE_SEMANTIC_CONSTRAINTS=true`
on the backend and ingestion service, or set `enableSemanticConstraints: true`
in Helm. Restart the services, including prewarmed chat workers, after
changing this flag. It is independent of profile summaries and Phase 5.
The [Phase 5 resolver](#publish-and-withdraw) retains precedence, including
clarifications and refusals. Other requests follow the
[general SQL path](architecture.md#enforcement-in-phase-6a).

**Apply a reviewed measure to an existing term**

1. Compile the glossary if necessary. Follow [Phase 6](#phase-6-expose-the-dashboard-and-authenticated-apis)
   to run one full profile and discover a relationship between the detail
   and parent tables. The parent must have a linked term and an eligible
   numeric measure. A sample or an inferred key alone cannot authorize a join.
2. In **Table discovery → Relationships** or **Review Queue**, select
   **Review a SQL constraint** on the comparison. Choose the parent measure,
   linked term, units, population, aggregation and join policy. Set any
   required issuer, unit column and half-open date range. Inspect the
   resolved keys and version, enter a rationale and record a decision.
3. **Stage** an approved version, then **Verify**. Verification uses a
   bounded read-only source snapshot. **Activate** only after checking
   the result. With enforcement enabled the next question uses the active
   version without a semantic reset or a fresh embedding.
4. Ask for totals across both tables and inspect the emitted SQL and rows.
   Check the version and history in either view. **Withdraw** keeps the
   formerly active scope protected. A suspended version needs fresh
   evidence and a newly reviewed, verified and activated replacement.

### 6A.1. Persist reviewed semantic constraints

Add immutable constraint versions to the catalog. Bind each to source and
catalog IDs, a term and measure, the population, effective dates, units,
row grain and allowed aggregations. Record ordered key pairs, join direction,
cardinality, permitted and prohibited joins, and any required pre-aggregation.
Capture conditions such as issuer or accounting period explicitly.

Link each version to the discovery evidence, reviewer decision and publication
receipt. Extend the existing review and publication workflow to verify and
activate these constraints separately from Phase 5 calculations. Preserve
certified definitions and keep unreviewed findings advisory.

### 6A.2. Retrieve constraints with semantic context

Resolve applicable versions by database, tables, terms and measures as
retrieval expands the join path. Give the model authorized guidance on
keys, aggregation and the risk of repeating rows. Apply source permissions,
zone restrictions and PII rules to every contributing binding. Recheck the
actual SQL against the catalog even when retrieval omitted a relevant rule.

### 6A.3. Generate SQL at the requested grain

For a question covering all web order lines, group `outbound_shipment_line`
by `(web_order_id, order_line_no)` and sum `shipped_qty`. Start from
`web_order_line` and left join those totals on `(web_order_id, line_no)`.
This preserves lines without shipments and counts each line's
`net_merchandise_amount` once. When combining several detail tables,
aggregate each independently to the shared grain. Apply the reviewed
time interval and unit rules before combining records.

### 6A.4. Correct or block unsafe SQL

Extend the [SQLGlot checks](../../../auto_ontology/retrieval/text_to_sql/react/run_sql.py)
for exploratory `run_sql`, final `submit` and `run_sql(final=true)`. Trace
aliases, subqueries and common table expressions back to source columns.
Validate the statement that would execute against the
[enforcement policy](design-choices.md#semantic-enforcement-in-phase-6a).
On a violation, tell the agent which permitted keys, filters or aggregation
would resolve it. Have it regenerate the query and revalidate every revision
within the existing tool and SQL budgets.
If safety remains unresolved, withhold the answer. Neither resubmission
nor a final attempt can waive a rule or return an unvalidated draft.

### 6A.5. Revalidate when evidence changes

Track dependent versions across schema changes, loss of key uniqueness,
changes in source scope and evidence that contradicts approved cardinality.
Suspend affected rules, record the reason and return them to review. Keep
their scope protected against unrestricted SQL until a replacement passes
verification and activation. Recheck each caller's access independently.

### 6A.6. Explain decisions in the dashboard and chat

Extend the [authenticated gateway](architecture.md#authenticated-web-interface)
to inspect, review, stage, verify, activate and withdraw constraint versions.
Show the required grain, joins, evidence, version and validation status in
**Relationships** and **Review Queue**. Explain corrections and blocks in
chat, including the applicable rule and any required pre-aggregation, subject
to the caller's access. Show reviewers why a version became invalid.

### Phase 6A acceptance criteria

The [SQLTerrain regression](../../../auto_ontology/ingestion_service/tests/verify_constraint_references.py)
uses scripted model turns, live PostgreSQL retrieval and a read-only source.
Run against a migrated scratch catalog with no existing entry for the source.
Set `PROFILE_TEST_SQLTERRAIN_DSN` to the small PostgreSQL release and run
`uv run pytest auto_ontology/ingestion_service/tests/verify_constraint_references.py -q`.
The test exercises the authenticated backend, captures statements at the
connector and checks both the returned rows and chat text. The [catalog
tests](../../../auto_ontology/ingestion_service/tests/test_semantic_constraints.py)
cover suspension and restoration. [SQL tests](../../../auto_ontology/retrieval/text_to_sql/tests/test_constraint_sql.py)
and [tool tests](../../../auto_ontology/retrieval/text_to_sql/tests/test_enforcement.py)
cover permitted shapes, corrections, budgets and access changes.
Live-model coverage across the full question set belongs to Phase 7.

Use the SQLTerrain 1.2.0 small warehouse for the split-shipment regression.
Keep the following expected values in the independent evaluator, away from
generation prompts, retrieval and rule definitions. Check both the SQL
sent to the connector and the result returned to the user.

| Case | Required outcome |
| --- | --- |
| Split shipments | Identify 742 order lines with multiple shipment rows. Count net merchandise once per order line for USD 2,670,665.00. Prevent the raw left join that produces USD 2,856,677.25. |
| Unmatched orders | For the all-orders population, retain three lines with five ordered units and no shipment. Verify 31,453 units ordered and 31,448 shipped. |
| Composite keys and multiple details | Reject a missing key component even if it appears constant in the sample. Accept independently aggregated details joined on complete keys. |
| Conditional rules | Exercise both sides of an effective date boundary, a different issuer and incompatible units. Require an applicable rule for conversion. |
| Equivalent questions | Exercise paraphrases and follow-ups outside the Phase 5 alias list. Verify the same constraints and totals at the same grain. |
| Correction and refusal | Accept a validated correction. Block an unchanged retry, a disguised violation through a subquery and an unsafe final attempt even with no budget left. |
| Drift and access | Break uniqueness or change a binding. Verify suspension and no unrestricted fallback. Revoke one caller's access and check that explanations reveal no restricted details. |
| Compatibility | With enforcement disabled, preserve prior query behavior and publication records. With it enabled, preserve unrelated queries and Phase 5 decisions. |

## Phase 7. Benchmark, monitor and expand

**Planned after Phase 6A.**

### Independent evaluation

Use isolated PostgreSQL catalogs for each configuration and dataset.
Run all 100 example questions, ten per level, with the same model version,
settings, source grants and budgets in fresh sessions. Keep each question
fixed across all four configurations and both warehouse variants.
Start with small profiles and repeat on full profiles before release.
Use SQLite as an independent reference following the
[type and unit conventions](design-choices.md#portability).

| Configuration | Enabled capabilities |
| --- | --- |
| Baseline | Current Auto-Ontology ingestion, sampling and answering, with all new features disabled |
| Statistical profiling | Baseline plus Phases 1–3 and eligible factual summaries, without business rule discovery |
| Business discovery | Statistical profiling plus Phase 4 checks, model proposals and reviewed, verified definitions |
| Semantic enforcement | Business discovery plus active Phase 6A constraints in retrieval, generation and pre-execution validation |

Record the unreviewed findings before human intervention. Log the scope
of review and report reviewed results separately. For restricted evidence,
score deterministic detection and appropriate withholding separately from
model behavior. Never remove suppression to improve a benchmark score.

| Suite | Required evidence |
| --- | --- |
| Chinook and controlled fixtures | Repeat the regression counts, known statistics, null handling, snapshot, permissions and failure tests. |
| SQLTerrain levels 1–6 | Check lookup, filtering, grouped summaries, joins, unmatched records and staged measures. |
| Levels 7–8 | Verify sequences, windows, effective histories and as-of populations. |
| Levels 9–10 | Verify aggregation grain, conflicting records, independent reconciliation and appropriate uncertainty. |
| Maintainer discovery cases | Cover all 12 historical cases and both expansion cases across 4A–4G, including the paired supplier test and irrecoverable detail. |
| Semantic enforcement | Run the [Phase 6A regressions](#phase-6a-acceptance-criteria) with unsafe queries and compliant controls, including legitimate detail-level questions. |

Use a separate evaluator to supply questions and score results. Only the
analyst database and ordinary documentation enter the system under test.
Isolate example SQL, evaluator queries, scenario keys, variant labels,
worked answers, tutorial solutions and reconciliation reports from the
catalog, prompts, embeddings and prior conversations. Check metadata and
connection display names for leaks. Report tutorial regressions separately
from blind discovery. Never tune against the held-out answers.

Score value, SQL correctness, population, grain, units, time basis, evidence
and appropriate uncertainty per question. Inspect generated SQL and returned
rows independently. Record unsupported claims, skipped questions, truncation,
elapsed time, statement counts and source query cost. Compare enforcement
against each of the other three configurations on the same questions.
Report how often the answer uses the correct aggregation grain, how many
unsafe joins the validator prevents, how many corrections yield a verified
answer and how many compliant queries it blocks. Publish denominators and
regressions for each suite, including unsuccessful attempts. Count a refusal
separately from a successful correction.

**Release gate.** With enforcement enabled, require zero executions of SQL
that violates a known active constraint in the deterministic suite, including
exploratory queries. Pass the deterministic checks and all maintained case
expectations for each profile against the private reference. Require correct
paired conclusions with supporting evidence and an explicit limit on
unrecoverable detail. Require more fully correct answers on levels 7–10
than baseline without increasing unsupported claims. Record ties or failures
as open gaps. Do not claim improvement from successful SQL execution alone.

### Operations and connector rollout

1. Reuse the [ingestion scheduler](../../../auto_ontology/ingestion_service/scheduler.py)
   with an opt-in daily schedule per connection and explicitly selected
   table IDs. Let administrators configure coverage and enable or disable
   each schedule in settings. Wait for catalog ingest. Check the next due
   time on startup to avoid extra scans after a restart. Skip overlapping scans.
2. Compare compatible full scans for drift. Track elapsed time, tables
   completed, timeouts, cancellations, failures and profile age. Log IDs
   and safe error categories. Keep the latest successful profile per mode
   and prune ordinary history after 30 days. Retain evidence referenced by
   reviewed versions for audit, subject to earlier privacy removal.
3. Add DuckDB and MySQL adapters behind the [connector capability checks](design-choices.md#portability).
   Run the same fixture suite against each engine before enabling it.
   Document supported metrics, cost limits and any differences in semantics.

**Acceptance.** Meet the release gate. Verify a restart does not duplicate
work, a disabled schedule starts no scans and cancellation releases resources.
A rise from 2% to 7% missing triggers review. A schema change or a
sampled run prevents that comparison. Exercise a slow query, revoked access,
worker termination, a PII tag added after a scan and a large table under
concurrent chat traffic. Confirm limits hold and chat remains available.

## Release checks and rollback

Use a dedicated catalog and the [Chinook launcher](../../../dev_tools/chinook_poc.sh)
with the [local infrastructure instructions](../../infrastructure.md). Put
synthetic edge cases in a separate test database so the pinned seed remains
unchanged. Validate each result against the source with independent queries.
For example, the following read-only check uses the same three reference
values as the launcher.

```sql
SELECT
    (SELECT COUNT(*) FROM public.track) AS tracks,
    COUNT(*) AS invoices,
    SUM(total) AS invoice_sales
FROM public.invoice;
```

The expected row is **3,503 tracks, 412 invoices and 2,328.60 in sales**.

| Check | Expected result |
| --- | --- |
| Upgrade with profiling disabled | No additional source scans. Existing ingestion, sampling and question answering still work. |
| Compare the same table in both modes | Coverage and collection time are visible. A sampled result cannot replace a full result. |
| Change data during a multi-query scan or comparison | All participating measurements use one snapshot. A subsequent run sees the change. |
| Remove a table from scope or tag a column as PII | No subsequent read, prompt or scheduled job exposes restricted metrics. |
| Fail one table in a multi-table run | Other tables complete. The run reports a partial result and identifies the failure. |
| Disable Phase 6A independently | Ordinary queries resume their previous behavior. Phase 5 routing and all reviewed versions and publication receipts remain intact. |
| Disable the feature after rollout | Schedules and discovery stop, outstanding work drains or cancels and the compiler resumes its existing behavior. |

Roll out first to Chinook, then validate SQLTerrain before enabling manual
scans on selected PostgreSQL tables. Enable enforcement separately after
the Phase 6A checks pass. To roll back enforcement alone, disable its flag
and repeat an ordinary question and a Phase 5 governed question. Verify the
previous behavior and unchanged publication receipts.

Enable schedules only after measuring cost and latency. For a full rollback,
disable enforcement, profiling, summaries and discovery,
stop new dispatches and cancel outstanding work. Leave the additive catalog
tables in place. Disabling discovery does not revert published definitions.
Restore affected definitions from their verified prior versions through the
governed publication workflow and check readback. No semantic reset or
source database change is required.
