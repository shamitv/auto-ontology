<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen comparison with original names and DDL

[Scope and decisions](README.md) · [Implementation phases](implementation-plan.md)

Run three independent before-and-after pairs on each of two databases.
The study asks whether the revised wheel explains the data better, helps
owners review linked concepts and preserves the catalog in exports.
It also measures the cost of automatic generation.

## Prior observations

One earlier run per database used the local 1.4.0 wheel with intact DDL.
These observations motivate the checks. They do not count as the fresh
control runs and say nothing about the revised wheel's performance.

| Earlier observation | Chinook | Northwind |
| --- | ---: | ---: |
| Base tables and fields with automatic text | 63/75 | 86/101 |
| Base tables and fields with a reviewed proposal | 75/75 | 100/101 |
| Primary checks passed at compilation | 1/9 | 4/9 |
| Primary checks passed after model review | 9/9 | 7/9 |
| Additional checks passed after model review | 14/14 | 11/14 |
| Declared links preserved in native YAML | 11/11 | 13/13 |
| Declared links preserved in the Ossie ZIP | 9/11 | 9/13 |
| Seconds from request to dictionary completion | 229 | 770 |

The earlier Northwind run returned 114 reviewed proposals for 118 view
entries while skipping view profiling. Several claims about what one row
represented were wrong. Offline Cortex conversion failed on an unquoted
identifier. Chinook converted with a bridge and its two links missing.

## Freeze the inputs

**Control.** Preserve the current wheel before changing the code. Record
its SHA-256, source revision, UI manifest and Python environment. If a
rebuild is needed, identify it as a rebuild and verify parity. Record the
same details for the candidate. A shared package version cannot identify
the two builds.

**Fixtures.** Load the repository's [Chinook SQL](../../../dev_tools/fixtures/sql/chinook.sql)
and the [pinned Northwind seed](../database-documentation/northwind-benchmark.md#reference-and-isolation)
into separate empty SQLite reference files. Use the seed revision and
checksum from that reference. Skip optional row generation. Use only the
source and scoring definitions from the earlier studies. Discard their
schema-stripping steps.

| Expected source inventory | Chinook | Northwind |
| --- | ---: | ---: |
| Ordinary tables | 11 | 13 |
| Base columns | 64 | 88 |
| Base rows | 15,607 | 3,310 |
| Declared foreign keys | 11 | 13 |
| Views | 0 | 16 |
| View columns | 0 | 102 |

Before every run, use SQLite backup into a new, read-only source. Omit
both `--bare` and `--layout` in the [harness](../../../dev_tools/check_documentation.py).
Retain all original identifiers, column order, types, defaults, constraints,
indexes, triggers and view SQL. Compare schema definitions, ordered keys,
row counts, typed values and binary data with the reference. Check the copy's
own digest again after shutdown. SQLite backup may change file headers.

**Models.** Use `Qwen4-35B-A3B-Uncensored-NVFP4` for author and independent
review calls and `nemotron-3-embed-1b` for embeddings, as in the earlier run.
Verify reported model IDs before starting. Keep reranking off. Record model
builds where available, decoding settings, prompt revisions, feature flags,
limits, retries and any service changes. Do not substitute another model
silently. Keep endpoint addresses and credentials out of the report.

**Consent.** For these public fixtures, match the prior setting by enabling
eligible examples in both arms. Configure this on the candidate before its
first worker starts. Test default behavior with examples off separately.
If consent cannot be matched, fix the harness before starting the scored
runs. Verify that suppressed fields stay out of the new evidence paths.

## Run order and isolation

| Pair | Chinook order | Northwind order |
| --- | --- | --- |
| 1 | Control, candidate | Candidate, control |
| 2 | Candidate, control | Control, candidate |
| 3 | Control, candidate | Candidate, control |

Run sequentially by pair, Chinook then Northwind. Give each of the 12 runs
a new virtual environment, application directory, source path, output
directory and session. Use the installed interpreter in isolated mode
outside the checkout. Verify module origins. Start with no prior imports,
approved links, glossary entries, vectors, settings cache or chat history.
Pass only the configured source and required model settings to the worker.

The evaluator owns all reference answers, scoring lists and source checks.
Do not feed them to either model. In separate tests, rename unrelated
objects, change layouts, alter a formula and reverse an association.
Expected interpretations must follow the changed evidence. Never change
the benchmark fixtures to make a test pass.

### Capture each stage once

| Stage | Control | Candidate |
| --- | --- | --- |
| Compiled catalog | Capture before the manual request. | Capture the same immutable compiled revision before any owner action. A job may already be drafting. |
| Dictionary | Request one refresh when ready. | Observe automatic generation. Never send a second refresh to start timing. |
| Pending review | Save all proposals, issues and safe evidence references. | Also save view evidence, glossary concepts and proposed links. |
| Before approval | Compare the unchanged catalog with the first capture. Request preflight, native and Ossie downloads. | Perform the same checks. Record any block with its stage and reason. |
| Owner decisions | Apply the fixed field decisions below and export again. | Apply the same field decisions and the separate concept scenario. Export again. |
| Readback | Check the original instance and import into a fresh compatible store. | Check the same paths, including stale and untrusted concept handling. |

Instrument the harness before its temporary store is removed. Use the public
API for decisions. The worker must never read the evaluation directory.
If an action is unavailable on the control, mark that capability absent.
Do not award a pass for a missing feature. Keep blocked, partial and failed
runs in the results. Preserve diagnostics before cleanup. If infrastructure
fails, log the attempt and rerun the entire affected pair on new stores.

Record source registration, compilation, index readiness, first successful
query, draft start, draft completion, decisions and reindex completion.
Report elapsed time from registration and active dictionary time separately.
Count calls and input and output tokens by stage, including retry and resume.
Avoid a live chat request during scored model generation. Exercise concurrent
chat separately with a deliberately held documentation batch.

## Scoring

### Base tables and measures

Use the existing [Chinook rubric](../database-documentation/benchmark.md#scoring-protocol)
and [Northwind rubric](../database-documentation/northwind-benchmark.md#scoring).
Score the nine primary checks and fourteen additional checks separately
per fixture and stage. Use the mapped semantic description when available
for catalog text. Score only actual pending proposals for model review.
Never substitute an earlier description for a missing proposal.

Award one point for a useful and accurate definition. Score a vague,
unsupported, false, missing or unresolved definition zero. Record prudent
abstentions separately from false assertions. Hide build labels and randomize
the presentation of paired prose during human review. Save a reason and
evidence reference for each disagreement or borderline call.

Check these discriminating cases in the reference database before scoring.
They are observations for the evaluator only.

- Chinook contains 214 video tracks. The recording size must apply across
  formats. All invoice quantities are one, so two matching formulas cannot
  establish which calculation the business uses.
- In Northwind, 658 of 2,155 order lines differ from the recorded product
  price. All 77 products have a difference. Check both record roles and
  the comparison's matched, mismatched and excluded counts.
- The extended-price expression applies a fractional discount. Verify
  that the reviewer preserves the scale. A bare description of a discount
  cannot distinguish it from a currency amount.
- Keep an unresolved inventory direction visible to the owner if the
  evidence cannot establish it. Do not improve a score by guessing.

### View checks

Score one row-meaning check for every Northwind view. Evaluate descriptions
against the original SQL even when the name suggests something else.
For each of the 102 output fields, separately check source references,
operation, aggregation level and any claimed unit or filter. Evaluate
formula and filter evidence as well as the words shown to readers.

| Northwind view | What one row represents or what the query establishes |
| --- | --- |
| Alphabetical list of products | One current product with category information. The SQL gives no alphabetical ordering guarantee. |
| Category Sales for 1997 | One category name with a sum over the underlying product sales view. |
| Current Product List | A product ID and name selected by the discontinuation flag. |
| Customer and Suppliers by City | A distinct projected party tuple from the union of customer and supplier records. |
| Invoices | A product line joined to order details, with 2,155 rows across 830 orders. Check that the salesperson expression yields zero in this SQLite source. |
| Order Details Extended | An order line with its product and an amount calculated from price, quantity and discount. |
| Order Subtotals | One subtotal per order, summing discounted lines. |
| Orders Qry | An order joined to its customer, preserving separate shipment and customer fields. |
| Product Sales for 1997 | A category and product name pair aggregated over a shipping-date interval. |
| Products Above Average Price | A product whose recorded price exceeds the average product price. |
| Products by Category | A product with category information, filtered by discontinuation status. |
| Quarterly Orders | A distinct customer projection for the order-date interval. There are 86 rows and no quarter grouping. |
| Sales Totals by Amount | An order meeting a subtotal threshold and a shipment-date condition. |
| Sales by Category | A category ID, category name and product name group, using order dates and extended amounts. |
| Summary of Sales by Quarter | A shipped order with its subtotal. There are 809 orders and no quarterly grouping. |
| Summary of Sales by Year | A shipped order with its subtotal. There are 809 orders and no annual grouping. |

Chinook has no views. Mark that part inapplicable. Keep the synthetic
tests for windows, unsupported dependencies and quoted names separate.

### Linked concepts and owner review

Freeze reference concepts as roles and supporting paths, allowing equivalent
wording. Include catalog item versus invoiced item, playlist membership,
employee supervision, product price versus line price, line discount and
extended amount, order subtotal, carrier and employee territory assignment.
Require coverage of both source fields and derived values where available.

Count required roles explained, correct proposed links, false links,
missing links, unsupported concept merges and stale approvals. Evaluate
each relationship's endpoints, meaning and direction. A derivation cannot
stand in for an equality. Score glossary support separately from existing
table and field descriptions. Report unsupported features on the old wheel.

After scoring pending output, use the same disposable instances for owner
actions. Keep the following script in the evaluator. Never supply these
decisions or edit text to a model during the scored pass.

| Action | Chinook | Northwind |
| --- | --- | --- |
| Approve one reviewed association | `PlaylistTrack` | `EmployeeTerritories` |
| Edit a measure | Set `InvoiceLine.Quantity` to “Number of units billed on this invoice line.” | Set `Order Details.Quantity` to “Number of product units ordered on this line.” |
| Reject a proposal | `Customer.City` | `Customers.City` |
| Leave pending | `Employee.Title` | `Employees.Title` |

If a target is missing, protected or unresolved, record that outcome and
do not pick a substitute. Wait for reindexing between decisions where
required. Check the catalog, viewer account and downloads. Require the
approved or edited text to survive export. For rejected and pending items,
verify the original text is unchanged and approval remains absent.

On the candidate, approve one linked concept and reject another. Restore an
earlier revision and verify the target fields stayed unchanged. Exercise a
changed view or revoked dependency on a separate copy after scoring. Never
modify the sources used for the paired quality comparison.

### Export and conversion checks

1. Compare eligible object IDs through qualified names and source references.
   Check all 11 base tables and 64 fields for Chinook. For Northwind check
   13 base tables, 88 base fields, 16 views and 102 view fields. Include
   the two empty tables and all bridge tables.
2. Match every declared primary key in order, nonredundant unique keys and
   each complete foreign-key group by child columns, parent columns and
   direction. Treat a repeated unique constraint on the same primary key
   as redundant. Require 11 declared
   relationships in Chinook and 13 in Northwind. Two Northwind links have
   no child rows. Report that separately. Keep active inferred view links,
   pending candidates and duplicates in separate counts.
3. Compare native YAML, all three Ossie members, the reimported model and
   the offline Cortex output. Resolve aliases back to source fields across
   facts, dimensions and time dimensions. Check field descriptions, keys,
   role changes and link endpoints. Do not accept equal totals alone.
4. Pin the offline Snowflake converter at revision
   `20af762ca6d1dc73a4691d020b24df2729cd12b7` of Apache Ossie converters
   and record its package version. Feed the exported `semantic_model.yaml`
   directly to it. Any manual quoting or reconstruction disqualifies the
   result from the scored path. Inspect the resulting model for losses.
5. Check warnings against actual unsupported mappings or lost glossary
   links. Require a visible warning even if the package's own extension
   preserves them. An invalid source, a lost structural member, a reversed
   link or an undisclosed loss fails the relevant stage. No live Snowflake
   access is needed.

## How to judge the change

**Structural checks are mandatory.** Each candidate run must preserve
the eligible schema and links. The negative tests must verify refusal of
unsafe output. Check for leaked drafts, samples, restricted material and
unauthorized approvals. Correct warning-only cases must still download.

**Compare quality by fixture.** Report each score, paired changes, the
median and range. Count improvements, retained passes, regressions and
persistent gaps. Aim to preserve the existing base scores on each fixture,
improve the Northwind measure and view checks and eliminate unsupported
grouping claims. Report any missed target. Do not average the two fixtures
or combine coverage with correctness.

**Check operational behavior separately.** Verify exactly one automatic
pass per new source, consent off by default, successful query readiness
during drafting, bounded retries, cancellation and recovery. Compare model
usage and time to first query alongside definition quality.

**Deliverables.** Save the study in this directory as `results.md`,
`runs.csv`, `definitions.csv`, `views.csv`, `concepts.csv` and
`exports.csv`. Include the tool versions, artifact hashes, limitations
and a prioritized list of defects. Keep raw source copies, model requests,
credentials, unrestricted captures and session data private. Three pairs
can reveal variability on two public samples. They cannot establish a
general accuracy rate for private schemas.
