<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen documentation results with original names and DDL

[Comparison protocol](benchmark.md) · [Builds, hashes and verification](validation.md) · [Implementation](implementation-plan.md)

**The strongest gains were in views, linked concepts and structural export.**
The candidate explained 47 of 48 Northwind view rows across three runs,
up from 5 of 48. Both databases retained every declared relationship
through Apache Ossie and offline Cortex conversion. All targeted glossary
roles were present. Owners still need to check business definitions.
The candidate lost one primary Northwind check in every pair. All 12
runs finished with some definitions withheld or unresolved.

## What the scores measure

Each pair compares the frozen control wheel with the revised wheel in
fresh virtual environments. Every run started with a new application
store and a verified, read-only database copy with names, values, keys,
indexes and view SQL intact. No prior decisions or chat history carried
over. Fixture-specific checks stayed in the evaluator. The three pairs
per database ran in the [specified order](benchmark.md#run-order-and-isolation).

Both builds used Qwen4-35B-A3B-Uncensored-NVFP4 for generation and
review with reasoning effort set to `none`. Eligible examples were enabled
for both public databases. The installed UI default was tested separately
with examples off. The [validation record](validation.md) explains the
excluded parser diagnostics and the full restart with the corrected build.

Prose scores are agent judgments against the frozen rubric. Agents
reviewed shuffled text with build labels hidden, assigning identical
wording for the same target a consistent score. No human domain owner
adjudicated the results. Structural checks used catalog, SQL and artifact
comparisons. These are paired observations from two databases, too few
to estimate general accuracy.

## Base tables and measures

Each cell shows control → candidate. Coverage counts table and field
definitions available to review. The two quality scores count passes on
separate, predefined subsets. A missing proposal scores zero even if the
initial catalog has an acceptable definition. All scores precede owner edits.

| Database and pair | Reviewed coverage | Primary / 9 | Additional / 14 |
| --- | ---: | ---: | ---: |
| Chinook 1 | 72 → 74 of 75 | 8 → 8 | 13 → 14 |
| Chinook 2 | 73 → 74 of 75 | 8 → 8 | 13 → 14 |
| Chinook 3 | 73 → 74 of 75 | 7 → 7 | 13 → 13 |
| Northwind 1 | 99 → 97 of 101 | 7 → 6 | 12 → 13 |
| Northwind 2 | 99 → 98 of 101 | 7 → 6 | 13 → 13 |
| Northwind 3 | 99 → 97 of 101 | 6 → 5 | 13 → 13 |

Medians below include the observed range in parentheses when scores varied.
A positive change means the candidate passed more checks or covered more entries.

| Database and check | Control | Candidate | Paired changes |
| --- | ---: | ---: | --- |
| Chinook coverage | 73 (72–73) | 74 | +2, +1, +1 |
| Chinook primary | 8 (7–8) | 8 (7–8) | 0, 0, 0 |
| Chinook additional | 13 | 14 (13–14) | +1, +1, 0 |
| Northwind coverage | 99 | 97 (97–98) | −2, −1, −2 |
| Northwind primary | 7 (6–7) | 6 (5–6) | −1, −1, −1 |
| Northwind additional | 13 (12–13) | 13 | +1, 0, 0 |

**Initial catalog.** Coverage before the documentation pass stayed at
63/75 on Chinook and 86/101 on Northwind in every run. Chinook primary
scores were 3, 3, 2 → 3, 2, 2 and additional scores were 7, 6, 5 → 6, 7, 5.
Northwind primary scores were 4, 2, 4 → 3, 5, 5 and additional scores
were 6, 6, 6 in both builds. See [all 552 scored definitions](definitions.csv)
for text, withheld entries and reasons by stage.

**Chinook.** The candidate described file size across formats in all
three runs. The source includes 214 video tracks. It withheld `Artist`
twice and `Album` once. In pair 3, the album description repeated the
label and the playlist text implied listening only. All 2,240 invoice
lines have quantity one. Multiple formulas agree on all 412 invoices,
so agreement alone cannot establish billing policy.

**Northwind.** In pairs 1 and 2 the candidate lost the explanation
of pack contents or selling unit for `Products.QuantityPerUnit`. In
pair 3 both builds repeated that label and the candidate also withheld
`Order Details`. Both builds called shipping destinations street
addresses despite nine PO boxes and inferred unshipped status from
21 missing shipment dates. Neither conclusion follows from the data.
The candidate left the direction of `UnitsOnOrder` unresolved in all
three runs. The control assumed incoming supplier orders. Both scored
zero, with less risk of publishing an unsupported claim in the candidate.

**Measure evidence improved.** All three candidate runs explicitly
compared the order-line price with the product price. None of the control
runs reported this check. Of 2,155 lines, 1,497 prices matched, 658
differed and zero were excluded. All 77 products had a difference.
The extended-price formula supported a fractional discount, which the
candidate captured in the base definition and linked concepts in all
three runs. This evidence did not consistently reach view field prose.

## Northwind views

| Check | Pair 1 | Pair 2 | Pair 3 | Median and range | Paired changes |
| --- | ---: | ---: | ---: | --- | --- |
| Row meaning / 16 | 2 → 16 | 1 → 15 | 2 → 16 | 2 (1–2) → 16 (15–16) | +14, +14, +14 |
| Field wording / 102 | 83 → 92 | 83 → 92 | 82 → 92 | 83 (82–83) → 92 | +9, +9, +10 |
| Structured field lineage / 102 | 0 → 102 | 0 → 102 | 0 → 102 | 0 → 102 | +102, +102, +102 |

The control lacked structured lineage. Wording was evaluated independently.
All candidate runs passed the SQL checks for all 16 views, including joins,
filters, ordering, grouping and row counts. Each output had traceable
inputs and operations. In pair 2 the reviewer withheld the `Invoices`
row definition. Chinook contains no views.

The SQL for `Quarterly Orders` returns 86 distinct customer projections.
The two sales summaries by quarter and year each return 809 shipped orders.
None of the three groups by a calendar period. `Invoices` contains 2,155
product lines across 830 orders. The salesperson expression uses numeric
addition in SQLite and evaluates to zero. These distinctions are visible
in the [view checks](views.csv).

The same ten field descriptions missed the business meaning each time.
They covered pack contents twice, the union's party label once, the
ship-to name twice, fractional discounts twice, freight twice and the
carrier identifier once. A correct source reference can still leave a
reader unsure what the value represents.

### Changes on the same targets across all three pairs

| Reviewed check | Newly passed | Stayed correct | Regressed | Missed by both |
| --- | ---: | ---: | ---: | ---: |
| Chinook primary | 3 | 20 | 3 | 1 |
| Chinook additional | 3 | 38 | 1 | 0 |
| Northwind primary | 0 | 17 | 3 | 7 |
| Northwind additional | 1 | 38 | 0 | 3 |
| Northwind view row meaning | 42 | 5 | 0 | 1 |
| Northwind view field wording | 43 | 233 | 15 | 15 |

## Linked concepts and decisions

The control had no independently reviewable glossary. Each candidate
covered all six requested roles and eight required supporting paths on
Chinook, and all eight roles and ten required paths on Northwind. These
scores apply to the selected roles. Other concepts still needed review.

| Candidate | Drafts | Reviewed | Unresolved | Verified paths / proposed |
| --- | ---: | ---: | ---: | ---: |
| Chinook, each run | 37 | 36 | 1 | 22/22 |
| Northwind 1 | 107 | 102 | 5 | 142/142 |
| Northwind 2 | 105 | 98 | 7 | 140/140 |
| Northwind 3 | 107 | 101 | 6 | 142/142 |

Paths count supporting claims on tables and fields, including derivations.
Several claims can use the same database join. The checks found no false
paths, unsupported merges or stale approvals. Some draft links still
needed independent review. Field decisions invalidated dependent drafts.

All six candidate runs passed approval, rejection, edit, restore,
viewer access, unchanged field text after concept review and native
readback. Each also passed the four scripted field decisions. Northwind
control 1 withheld the assignment table and returned 409 on approval.
The evaluator left that decision unfulfilled. The other three actions
succeeded. [Concepts and actions](concepts.csv) records these outcomes.

## Export and offline Cortex conversion

The following counts held before and after owner decisions in all three
pairs. Objects include views. Relationship counts include declared keys only.

| Standard output | Objects | Fields | Primary keys | Declared relationships |
| --- | ---: | ---: | ---: | ---: |
| Chinook native YAML | 11 → 11 | 64 → 64 | 11 → 11 | 11 → 11 |
| Chinook Ossie | 10 → 11 | 62 → 64 | 10 → 11 | 9 → 11 |
| Chinook Cortex | 10 → 11 | 62 → 64 | 10 → 11 | 9 → 11 |
| Northwind native YAML | 29 → 29 | 190 → 190 | 13 → 13 | 13 → 13 |
| Northwind Ossie | 27 → 29 | 186 → 190 | 11 → 13 | 9 → 13 |
| Northwind Cortex | failed → 29 | failed → 190 | failed → 13 | failed → 13 |

The control dropped one Chinook bridge and two Northwind bridges from
standard Ossie. Its embedded native copy allowed reimport despite that
loss. The offline converter failed on unquoted Northwind identifiers.
The candidate preserved case, key order and relationship direction
through the unmodified conversion path, including two Northwind links
with no child rows. Neither database had additional independent unique
keys to test. Synthetic checks cover those cases.

Northwind also retained 10, 9 and 10 active inferred view links across
the candidate runs. The 17 pending suggestions in five groups remained
separate. All 12 candidate export checkpoints passed the structural
checks, including fresh-store reimports of both formats. Readers saw
approved content only. See [the export ledger](exports.csv) for each
format, mapping coverage, warnings, checksums and description counts.
Description counts include object text as well as field text.

**Conversion limits matter.** Keyless views remain datasets with a
warning about object mappings. Native YAML and the embedded copy preserve
the eligible glossary. The pinned offline converter drops those extensions,
classifies all 64 or 190 fields as facts and omits type annotations on
two Northwind binary fields, picture and photo. Owners should curate
dimensions, time dimensions and measures before using a converted model.
No live Snowflake deployment was tested.

## Time and model usage

Medians show the range in parentheses. Paired changes are candidate
minus control in run order. Time is in seconds. The [run ledger](runs.csv)
includes input and output tokens, requests, retries and stage details.

| Chinook | Control | Candidate | Paired changes |
| --- | ---: | ---: | --- |
| Queryable signal | 72.6 (69.5–73.4) | 73.9 (69.0–75.5) | +2.1, +1.3, −0.4 |
| Active drafting | 23.8 (22.4–38.6) | 26.0 (25.7–26.6) | −11.9, +3.6, +1.9 |
| Start to draft completion | 103.1 (102.9–122.1) | 101.3 (96.5–102.9) | −19.2, −1.7, −6.4 |
| Draft calls | 39 (34–43) | 43 (42–43) | 0, +8, +4 |
| Draft tokens | 75,538 (66,056–80,631) | 74,703 (73,616–76,273) | −5,928, +7,560, +735 |
| Reindex after decisions | 41.0 (40.9–44.2) | 41.0 (39.7–41.0) | −3.3, 0, −1.3 |

| Northwind | Control | Candidate | Paired changes |
| --- | ---: | ---: | --- |
| Queryable signal | 195.2 (192.0–197.4) | 192.2 (189.3–202.7) | +5.3, −3.0, −2.7 |
| Active drafting | 66.1 (61.6–71.2) | 49.9 (46.4–51.2) | −16.3, −24.8, −10.5 |
| Start to draft completion | 273.5 (261.7–274.5) | 241.2 (238.3–251.6) | −21.9, −36.2, −20.5 |
| Draft calls | 99 (96–109) | 93 (89–98) | −6, −20, +2 |
| Draft tokens | 152,910 (151,326–169,924) | 142,771 (137,896–153,368) | −8,555, −32,028, +458 |
| Reindex after decisions | 78.5 (45.7–90.5) | 87.5 (87.3–158.3) | +112.7, −3.0, +8.8 |

The timed runs measured readiness followed by a successful catalog read.
An isolated worker test exercised an actual query during drafting. One
Northwind control could not approve the selected field, so the first
reindex comparison includes different amounts of work. The slowest
candidate reindex took 158 seconds. These small samples do not establish
a service-level guarantee.

## Remaining work in priority order

1. **Protect readers from unsupported claims.** Check categorical
   statements against exceptions and require positive evidence before
   treating a missing date as a business status. Keep ambiguous stock
   direction open for the owner.
2. **Recover useful base definitions.** Detect restated labels and retry
   withheld table definitions with narrower evidence. Preserve review
   requirements and report missing information when the retry fails.
3. **Carry business meaning through views.** For direct projections,
   reuse supported source roles and units. Validate changes in meaning
   for unions, calculations and joins. Recheck both wording and lineage.
4. **Validate downstream semantics.** Add a separate assessment of
   dimensions, type fidelity and portable glossary content before
   recommending a converted model for production.
5. **Investigate approval latency.** Trace reindex work by affected
   dependency and repeat under comparable load and identical decisions.
