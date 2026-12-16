<!--
SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Design choices for profiling and business rule discovery

*Phases 1–6A implemented · Phase 7 planned · [Architecture](architecture.md) · [Implementation plan](implementation-plan.md)*

## Coverage and cost

Start with PostgreSQL base tables and the [local Chinook deployment](../../infrastructure.md).
An administrator explicitly selects the tables to scan. Default profiling,
model summaries, model-assisted discovery and scheduled refreshes to off.
Default new profile requests to sampled mode. A scan covers the rows visible
to the configured source role at the time of its snapshot. Discovery requires
explicit full coverage. A schedule refreshes profiles only.

| Mode | Population | Interpretation |
| --- | --- | --- |
| Sampled | One bounded selection of up to 1,000 rows, shared by all metrics for the table | Describes only the observed rows. A row prefix can miss rare values. |
| Full | Every visible row in a consistent table snapshot | Exact counts for that snapshot. A later write can change the answer. |

Both modes calculate aggregates in the source. In sampled mode, use one
materialized, bounded selection in the aggregate statement so every metric
sees the same rows. Skip checks that require an unbounded read. Never estimate
the table size from the sample or silently downgrade a timed-out full scan.

Use the [PostgreSQL connector](../../../auto_ontology/connectors/postgres.py)
and its identifier quoting and timeout support. Add a read-only, repeatable-read
transaction around each full table scan or cross-table comparison. Separate
calls to the existing `execute` method would acquire separate transactions.
Combine basic counts before costlier sorts. Reread all source and control
tables used to decide a comparison within the same transaction, including
the denominators. Reject comparisons across connections.

Allow one active scan or comparison per connection. Keep the 120-second
statement cap and ten-minute limit per table or comparison. Default each
discovery run to 100 SQL statements, including controls and retries. Reserve
the planned statements for a whole comparison before starting it. Cap each
statement at the remaining time. Roll back on timeout, cancellation or a
failed check. Report unfinished comparisons separately and never select a
winner from partial results. Release the source connection before publication.

## Source metadata and identity

Read primary and foreign key definitions as ordered tuples. The existing
[column edges](../../../auto_ontology/dal/schema.py) pair columns but do not
identify which pairs belong to the same constraint. Add a constraint group
with ordered members alongside those edges. Reingest from the connector
when grouping is absent. Pairing columns by name or by their shared target
table can combine distinct relationships.

Record each table's grain (what one row represents), source, unit, currency,
decimal scale, time zone and relevant dates. Track whether each assertion
comes from the source schema, approved documentation or an inference. Store
the document revision and field binding. Keep conflicting assertions visible.
Distinguish the physical load key, the issuing system's business key and the
mapping to a shared entity. A later mapping cannot establish a historical
identity without a validity interval or an explicit retrospective policy.

## How to count missing and repeated values

Let **N** be the number of rows examined, **V** the number of non-NULL values
and **D** the number of distinct non-NULL values under the source's equality
rules. Store counts and compute percentages from them. Round only for display.

| Measure | Definition |
| --- | --- |
| NULL | `N - V`. A column's declared nullability is separate metadata. |
| Empty string | Non-NULL variable-length text with zero characters. |
| Whitespace only | Nonempty text matching PostgreSQL `^[[:space:]]+$`, including tabs and line breaks. |
| Blank | Empty strings plus whitespace-only strings. Excludes NULLs. |
| Populated | `V - blank_count` for text and `V` for other types. |
| Missing or populated percentage | Each category count divided by **N**, multiplied by 100. Total missing is NULL plus blank. |
| Distinct ratio | `D / V`. Count untrimmed text, including blanks. Show the percentage as `100 × D / V`. |
| Repeated occurrences | `V - D`, counting copies after the first occurrence of each value. |
| Duplicate rows | Sum of `group_size - 1` over groups of identical complete rows. Group matching NULLs together. Skip when any column is excluded or cannot be grouped. |

For example, the six values `NULL`, `''`, `'  '`, `'A'`, `'A'`, `'B'` contain
one NULL, one empty string, one whitespace-only string and three populated
values. The missing share is **50%**. There are four distinct non-NULL values
among five non-NULL observations, so the distinct ratio is **80%**. Conflating
NULLs and blanks before counting would hide the reason for missing data.

An empty table has zero counts and undefined percentages. An all-NULL column
in a nonempty table has 100% NULLs and an undefined distinct ratio. Represent
undefined results as unavailable with a reason. For fixed-width character
types, flag padding semantics and withhold the empty/whitespace split if the
source cannot preserve it.

Keep physical counts stable when meanings change. An explicit sentinel can
mean that an event did not occur. A NULL end can describe an open interval.
A missing related row and a missing expected observation require separate
populations and denominators. For example, measure missing promotion records
over eligible sale lines and blank codes over retained promotion records.
Use a left join with a non-null child key to tell the two cases apart.

## Type-specific statistics

| Type | Measures and interpretation |
| --- | --- |
| Numeric | Count finite values, negatives, zeros and non-finite values separately. Use finite values for min, max, sum, mean, population variance and population standard deviation. Preserve decimal precision for money. |
| Distribution | Use continuous percentiles at 5, 25, 50, 75 and 95 percent. P50 is the median. Show ten equal-width histogram bins, including the maximum in the final bin. Use one bin for a constant column. |
| Text | Measure min, mean and max character length over non-NULL text. Count leading and trailing whitespace, upper/lower/mixed case and shapes such as digits only or letters followed by digits. Use fixed patterns and retain counts only. |
| Category | For up to 25 distinct non-NULL values, compute frequencies using **V** as the denominator. Record ranked counts, the largest share and the number of categories below 1%. Keep raw labels out of the new profile. |
| Date and timestamp | Report earliest, latest, elapsed span, future count at scan time and gaps between distinct observed calendar days. Use UTC for zoned timestamps and preserve source-local dates for unzoned values. A gap alone does not imply missing records. |

Return unavailable statistics when there are no eligible observations.
Percentages of negative and zero values use the finite count. Text-pattern
and temporal percentages use **V**. A histogram bin's share uses the finite
count. Explicitly label unsupported operations for a type or connector.

## Segments and time

Start with approved source, period, entity, business key, location, channel,
transaction type, currency and unit dimensions. Compute relevant breakdowns
individually, then combine dimensions only for a stated question. Keep a
population count, exclusions and time basis with each result. Never add
different currencies or units without an approved conversion rule.

- **Historical changes.** Compare competing formulas by source and local
  trading period within a snapshot. Refine a change in which formula fits
  from period to day using informative transactions. Record the last and
  first supporting observations. If intervening dates lack evidence, report
  a range of possible change dates. Refresh-to-refresh drift answers a
  separate question.
- **Effective history.** Join using the full entity key and
  `start <= event_time AND (end IS NULL OR event_time < end)` for a
  start-inclusive, end-exclusive contract. Count zero, one and multiple
  matches per event. Test interval overlaps and uncovered periods. Use
  source-local trading dates for store policy and UTC instants for events.
  Keep effective, arrival, transaction and accounting dates distinct.
- **Missing observations.** Generate expected dates only within documented
  feed windows for entities expected to report. Compare observed keys with
  the calendar. Without evidence of cadence and membership, report a gap
  between observations and leave its cause open. A missing close has no
  measured quantity. Balances at different closes are not additive.

## From observations to findings

| Evidence | Proposed finding and limits |
| --- | --- |
| Full scan, `N > 0`, `D = V = N` and no blanks | Candidate single-column key. Keep declared constraints authoritative. |
| Between 2 and 25 distinct values and `D / V ≤ 0.1` | Possible category. Show the counts so a reviewer can distinguish a status field from a small test population. |
| Value below `Q1 - 1.5 × IQR` or above `Q3 + 1.5 × IQR` | Count potential outliers using `IQR = Q3 - Q1`. With fewer than four finite observations or zero IQR, skip this rule and explain why. |
| Declared or suggested relationship | Match every column of the ordered key. Coverage is matched child rows divided by children with complete keys. Count partial and entirely NULL tuples separately. Withhold the ratio when the denominator is zero. |
| Comparable full scans | Report row-count changes, percentage-point changes in missingness and changes in median and P95. Flag a missingness increase of at least five percentage points for review. |

Restrict relationship checks to selected, readable tables on the same
connection. Check both sides in the comparison's snapshot. Skip relationship
probes when [`semantic_fk_validation_enabled`](../../../auto_ontology/infra/feature_flags.py)
is off. The stored setting takes precedence over `SEMANTIC_FK_VALIDATION_ENABLED`.
If neither is set, `PREVENT_SEMANTIC_FK_DB_QUERIES=true` still disables probes.
Compare runs only when source, table, column, schema fingerprint, coverage
and metric version agree. Keep individual findings explainable. A negative
invoice total, for example, warrants investigation before anyone calls it
a refund or a data error.

## Grain and reconciliation

Test declared keys first. For candidate keys, extend repeated identifiers
with documented qualifiers such as issuer, site, business date and line
number. Group by the actual tuple and check missing parts and duplicate
groups by source and period. Avoid arbitrary combinations of every column.
Keep the smallest supported tuple and record counterexamples to shorter keys.
Uniqueness in a finite sample cannot establish a business identity.

For each candidate relationship, count zero, one and multiple matches from
both directions. Record unmatched complete keys, the maximum multiplicity
and the distribution of matches. For a parent amount `a` with `k` children,
an inner join contributes `a × k`. Compare totals at the original grain
and after joining. Report rows and amounts lost at `k = 0` separately from
extra copies at `k > 1`. Even complete child-to-parent coverage permits
inflation. Aggregate independent details before joining to their parent.

For overlapping feeds, group by the issuing event key across sources.
Compare payloads before counting matching copies once. Conflicting payloads
require a documented precedence rule or an unresolved finding. Separate
arrival copies from logical messages and order those messages by the
source sequence. Do not infer sequence from arrival time alone.

| Process | Independent comparison at a common grain |
| --- | --- |
| Merchandise | Compare candidate line totals per receipt with settled tenders after change and tax. |
| Supplier shipments | Compare logical updates per completed order line with independently received quantities at the destination. |
| Web fulfillment | Compare ordered quantities with dispatch allocations and confirmed pickups. Keep reservations separate from physical issues. |
| Inventory | Reconcile opening balance plus signed movements to the next comparable close. Report missing observations separately. |
| Returns | Trace returned units to the original sale and compare merchandise, taxes and refund amounts under the requested time basis. |
| Finance | Balance each journal before aggregation. Check actual settlements separately from instructions and postings. |

## Evaluating competing interpretations

1. **Define the comparison.** A predefined rule or an optional LLM proposes
   alternatives using approved metadata and permitted summaries. Each names
   a population, grain, unit, validity window, formula, independent evidence
   and an observation that could disprove it. A copy of the same feed cannot
   serve as independent evidence.
2. **Validate before execution.** Accept structured operations over known
   catalog IDs, such as summing logical events, selecting the latest version
   or adjusting an amount. Compile with allowlisted expressions and bound
   parameters. Reject free-form model SQL, unknown references, unauthorized
   inputs and unsupported operations. Apply the existing
   [read-query and catalog checks](../../../auto_ontology/retrieval/text_to_sql/react/run_sql.py)
   to each generated statement as well as the connector's read-only controls.
3. **Compare like populations.** Include ordinary controls where readings
   agree, informative cases where predictions diverge and controls outside
   the proposed scope. Validate completed events first. Keep the target
   event out of the comparison. Record eligible, matched, excluded and
   unexplained counts, signed differences, absolute differences and violations
   per alternative. Compare currency at the agreed decimal scale and exact
   quantities in matching units. Never allow opposite errors to cancel.
4. **Decide from evidence.** Support a candidate only when it uniquely fits
   the informative comparisons and controls in scope and has no unexplained
   contradictions. Ties remain ambiguous. With no independent observations
   or inadequate coverage, report insufficient evidence. If all candidates
   fail, retain their counterexamples and leave the question unresolved.
   When legitimate accounting policies answer different questions, label
   the alternatives and request the intended basis.

| State | Meaning |
| --- | --- |
| Observed | A measured fact with scope, denominator and snapshot. |
| Proposed | An interpretation awaiting evaluation. |
| Supported | One interpretation passes the distinguishing tests in scope. |
| Contradicted | Evidence conflicts with the proposed interpretation. |
| Ambiguous | Multiple explanations fit. Show two compatible alternatives when claiming information was lost. |
| Insufficient evidence | Missing, restricted or incomplete evidence prevents a decision. |
| Approved | A reviewer accepted this supported version for the specified use. Publication is tracked separately. |
| Superseded | A verified successor replaced this version for its stated scope. Retain applicable historical periods. |

Record rejection and requests for more evidence as reviewer actions. Keep
the original observations and verdict. New evidence creates a new version
for review. A change to scope, units, time basis or formula invalidates
pending approvals. Show the evidence and limitations instead of assigning
an uncalibrated confidence score.

## Privacy and semantic use

- Resolve the connection and current [table filters](../../../auto_ontology/catalog/table_filter.py)
  before SQL generation. Deny takes precedence. Reject ambiguous or invalid
  scope. Recheck eligibility before publication and on every read.
- Apply [PII tags](../../../auto_ontology/dal/pii.py) to all computations,
  including grouped rows and join checks. If a column becomes restricted,
  immediately hide and purge its historical metrics and dependent findings,
  including whole-row duplicates, segments and comparison evidence. Recheck
  dependent rules before further use. If tags cannot be read, withhold
  affected profiles. Tagging alone cannot identify every sensitive field.
- Keep row values, category labels, credentials and raw database errors out
  of profiling logs and model summaries. Restrict catalog reads to authorized
  users. Counts and extrema can still disclose information about small
  populations.
- Give the proposal model and compiler only successful full summaries less
  than 24 hours old that pass current scope checks. Send coverage, age,
  missingness, distinct ratio and eligible observations. Withhold model
  summaries for populations below ten non-NULL observations, including
  segments and controls. Prevent disclosure by subtraction across groups.
  Run permitted small-group comparisons in the source and route restricted
  findings to authorized review. Keep numeric extrema, examples and
  histograms out of these prompts. Test model assistance separately from
  deterministic checks that can work with restricted evidence.
- Bind every reusable rule to source, grain, unit, time basis, applicability,
  permitted joins, evidence version and review decision. Only approved,
  published and verified rules can guide reusable calculations. Retest
  dependent rules when drift or new counterexamples challenge their scope.
- Preserve the existing [semantic workflow](../../architecture.md#generate-an-ontology)
  when there is no eligible summary. Never promote a suggested key to a
  constraint, overwrite certified content or treat past counts as live
  answers. Re-query the source for current business questions.

## Semantic enforcement in Phase 6A

**PostgreSQL policy.** The independent `ENABLE_SEMANTIC_CONSTRAINTS` flag
defaults to off. Preserve the [Phase 5 governed calculation](architecture.md#governed-calculations-in-phase-5)
when its resolver handles a request. For ordinary generated SQL, apply
the [Phase 6A checks](implementation-plan.md#phase-6a-semantic-integration-and-sql-enforcement)
according to the following rules.

| Evidence or decision | Effect on a query |
| --- | --- |
| Sample, profile, inferred key or unreviewed finding | May guide a suggestion or prompt review. A measured frequency alone cannot authorize or prohibit a join. |
| Approved but unpublished version | Keep the decision for review. Continue enforcing any active predecessor in its scope. |
| Verified and activated version | Apply all compatible requirements for the bound source, measures, population, units and effective period. |
| Conflicting rules or unclear population | Reject conflicting activation. At query time, ask for the missing qualification or withhold the affected answer. Never choose by retrieval rank. |
| Suspended or withdrawn rule | Retain the protected scope and withhold affected calculations until a verified replacement applies. Respect privacy purges. |
| Caller lacks access to a required binding | Withhold the calculation for that caller without disclosing restricted details or changing the rule for others. |
| No applicable or reserved scope | Keep existing query checks and behavior. |

**Validate the grain.** Trace the columns each aggregate reads through
aliases and nested queries. Check each join against the full ordered key,
direction, cardinality and time predicates. A line amount can repeat even
when every shipment has a matching order. Require at most one matching
detail row per parent key before summing that parent measure. Aggregate
independent details separately. `SUM(DISTINCT amount)` would collapse two
different lines with the same price. A valid shipment-level count may
still use shipment detail directly.

**Correct or block.** The current [fanout check](../../../auto_ontology/retrieval/text_to_sql/react/fanout.py)
can warn about repeated values on a sampled single-column join and accept
an unchanged retry. Keep that behavior for advisory evidence. For active
constraints, check the final SQL after any dialect rewrite and before any
source execution. Require corrections to preserve the requested population,
grouping and units. If the validator cannot resolve protected lineage or
verify a correction, withhold the result. Never use a draft answer or a
second execution path to bypass the decision.

**Revalidate dependencies.** Recheck version and access at execution and
before returning results. A refresh can trigger review without changing
an approved definition. Suspend affected versions when schema, key,
cardinality or source policy changes invalidate their assumptions. Preserve
unaffected historical scopes. Require new evidence, review, verification
and activation to restore affected coverage. Keep only permitted audit
metadata when access or PII policy changes.

**Scope and limitations.** Version checks use catalog bindings, current
source settings and newly published full profiles and discovery evidence.
They do not rescan the warehouse on every question. After changing source
data, rerun the key or relationship check. Column counts alone cannot
detect all composite-key collisions. A withdrawn or suspended binding
keeps its reservation, even when a privacy purge removes the definition.

The supported path includes direct projections, grouped details, aliases,
subqueries and common table expressions. Effective-dated detail joins use
a grouped `LATERAL` subquery with an inclusive start and an exclusive or
open end. The validator withholds protected calculations with unresolved
lineage, unsupported set operations, windowed aggregation, arbitrary unit
conversion or joins outside the reviewed relationships. Unrelated queries
and other dialects keep their existing behavior.

## Portability

Use PostgreSQL for application development and SQLTerrain acceptance.
Use SQLite only for independent benchmark verification. Follow SQLTerrain's
[versioned type guide](https://github.com/shamitv/SQLTerrain/blob/13ba4446c352c5caf54ef79e0ca3438047f1347d/contract/v1.2/database-types.md)
to compare integer cents with exact decimal currency, and local dates with
the corresponding date fields. Normalize instants to UTC. Preserve the
existing SQLite connector behavior.

Declare supported metrics, snapshot guarantees, read-only execution, query
limits and cost controls per [connector](../../../auto_ontology/connectors/registry.py).
Gate full scans on those capabilities and a passing reference fixture. Add
DuckDB and MySQL next. Keep other connectors on their existing behavior until
validated. Require a billing cap before enabling scans on metered warehouses.
Show unsupported metrics explicitly and label any future approximations separately.
