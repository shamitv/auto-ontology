<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen follow-up on the remaining documentation regressions

[Causes and fixes](investigation.md) · [Builds, test results and order](validation.md) · [Scoring protocol](../benchmark.md) · [Previous results](../regressions/results.md)

**The revised wheel passed 22 of 23 Northwind checks and all 23 Chinook
checks in each of three repetitions.** Northwind gained two passes across
the three pairs. No previously passing definition failed on either
fixed list. Inventory direction still needs an owner. A separate linked
glossary check regressed once, and two table descriptions outside the
lists were less informative.

## Results before owner decisions

Each cell compares the previous wheel with the revised wheel. Coverage
counts reviewed proposals, including proposals whose wording failed.
The primary and additional lists test correctness on selected entries.
A missing, vague, unsupported or unresolved proposal earns zero.

| Check | Pair 1 | Pair 2 | Pair 3 | Median and observed range | Paired changes |
| --- | ---: | ---: | ---: | --- | --- |
| Northwind primary / 9 | 9 → 9 | 9 → 9 | 8 → 9 | 9 (8–9) → 9 | 0, 0, +1 |
| Northwind additional / 14 | 12 → 13 | 13 → 13 | 13 → 13 | 13 (12–13) → 13 | +1, 0, 0 |
| Northwind coverage / 101 | 100 → 100 | 100 → 100 | 100 → 100 | 100 → 100 | 0, 0, 0 |
| Northwind view rows / 16 | 16 → 16 | 16 → 16 | 16 → 16 | 16 → 16 | 0, 0, 0 |
| Northwind view wording / 102 | 102 → 102 | 102 → 102 | 102 → 102 | 102 → 102 | 0, 0, 0 |
| Northwind view lineage / 102 | 102 → 102 | 102 → 102 | 102 → 102 | 102 → 102 | 0, 0, 0 |
| Northwind glossary roles / 8 | 8 → 7 | 8 → 8 | 8 → 8 | 8 → 8 (7–8) | −1, 0, 0 |
| Chinook primary / 9 | 9 → 9 | 9 → 9 | 9 → 9 | 9 → 9 | 0, 0, 0 |
| Chinook additional / 14 | 14 → 14 | 14 → 14 | 14 → 14 | 14 → 14 | 0, 0, 0 |
| Chinook coverage / 75 | 75 → 75 | 75 → 75 | 75 → 75 | 75 → 75 | 0, 0, 0 |
| Chinook glossary roles / 6 | 6 → 6 | 6 → 6 | 6 → 6 | 6 → 6 | 0, 0, 0 |

Across 69 paired base checks per database, Northwind retained 64 passes,
gained two, lost zero and missed three in both builds. Chinook retained
all 69 passes. The medians hide the two gains. Chinook has no views.

### What changed for readers

- **Company name, Northwind pair 1.** “Name of the customer recorded
  on this customer record” became “Company name recorded for this
  customer.” The revised text distinguishes the organization from its
  contact. The other two controls already made this distinction.
- **Order-line price, Northwind pair 3.** “Unit price recorded in the
  order details table” became “Unit price recorded on this order detail
  record for the associated product.” All six runs compared 2,155 lines
  to the product price. 1,497 matched, 658 differed and none were excluded.
  The revised explanation keeps the price with the individual line.
- **Inventory.** All three revised drafts say “Quantity on order for this
  item, recorded separately from stock on hand.” Each then asks whether
  this represents incoming supply or outgoing demand. In the reference
  data, 16 of the 17 products with units on order also have stock on hand.
  The two quantities differ on 73 of 77 rows. This supports the distinction
  between the fields but cannot settle direction. Both builds leave the
  entry unresolved. All six Northwind dictionaries have partial status.
- **Previously intermittent failures.** The revised category descriptions
  cite the base product relationship in all three runs. Album descriptions
  allow video seasons, credits allow a show to be the associated entity,
  and employee addresses stay neutral about purpose. The [two supplementary
  checks](additional-roles.csv) passed in all twelve captures. These
  failures from the earlier study did not recur in the fresh controls
  either. The synthetic tests exercise the failing patterns directly.

The [552 scored definitions](definitions.csv) include the initial catalog
and the later automatic proposals. Compiled catalogs alone covered 86/101
Northwind and 63/75 Chinook entries each time. Before review, primary
scores were 3, 5, 3 → 4, 5, 3 on Northwind and 3, 3, 2 → 2, 2, 3 on
Chinook. Additional scores were 5, 5, 5 → 5, 6, 5 and 5, 7, 4 → 6, 4, 3
respectively. The [view checks](views.csv) include both wording and
independent tests against SQL.

## Remaining quality gaps

**Independent glossary review.** In Northwind pair 1 the revised wheel
left the extended amount unresolved. The formula, unit, row meaning and
input paths for this concept were identical across the six Northwind
runs. All three input references checked out. The separate link review
did not confirm the proposal in this run. It records a decision without
a rationale. The evidence cannot distinguish model disagreement from
a failed response for this individual decision. The field definition
itself passed. Inspect the [concept review and workflow records](concepts.csv)
for the separate outcomes.

**Table prose outside the fixed lists.** Every base table had a proposal.
Coverage alone missed two weaknesses in the [144 table descriptions](tables.csv).
All three revised Northwind runs described a shipper as grouping orders.
The controls explained that the company delivers orders, a clearer business
description. In Chinook pairs 1 and 3 the revised text repeated that one
customer row represents one customer. Those records would benefit from a
description of the role a customer plays in billing. These examples are
outside the reported 23 checks and deserve owner review.

## Relationships, decisions and conversion

All required glossary paths passed on each source, eight for Chinook and
ten for Northwind. The structural checks verified all 22 proposed paths
per Chinook run, 142 per revised Northwind run and 142, 142 and 140 on the
Northwind controls. No false paths or stale approvals were found. All 12
runs passed the scripted owner decisions, including edits, rejection,
restoration and viewer readback.

All [24 export checkpoints](exports.csv) passed before and after decisions,
including fresh-store imports and offline conversion through Apache Ossie.
Chinook retained 11 objects, 64 fields and all 11 directed foreign keys.
Northwind retained 29 objects including views, 190 fields and all 13
directed foreign keys, including two without child rows. The initial
Northwind catalog had ten active inferred view links except in control 3,
where it had nine. The differing link connected two company-name
projections. Each export preserved its own catalog. Seventeen pending
suggestions stayed separate.

The offline Cortex converter still assigns every field to facts, omits
two Northwind binary type annotations and drops glossary extensions.
Owners need to curate measures, dimensions and types before deployment.
There was no live Snowflake test.

## Cost and limits of this comparison

Times are in seconds. Medians show ranges in parentheses. See the
[run ledger](runs.csv) for individual calls, token splits and timings.

| Measure | Control | Revised |
| --- | ---: | ---: |
| Northwind drafting and review calls | 96 (95–98) | 94 (93–96) |
| Northwind drafting and review tokens | 161,591 (161,045–171,963) | 157,212 (155,338–164,288) |
| Northwind active drafting | 50.3 (47.8–53.0) | 49.5 (45.7–51.0) |
| Northwind start to completed proposals | 326.6 (311.4–343.0) | 331.2 (317.6–335.2) |
| Chinook drafting and review calls | 44 (43–44) | 43 (42–45) |
| Chinook drafting and review tokens | 79,257 (77,110–79,844) | 77,589 (75,813–81,910) |
| Chinook active drafting | 44.9 (44.1–44.9) | 47.0 (37.2–47.3) |
| Chinook start to completed proposals | 186.8 (175.7–198.3) | 187.2 (184.7–199.6) |

Both builds used Qwen4-35B-A3B-Uncensored-NVFP4 for generation and review
with reasoning effort set to `none`, plus nemotron-3-embed-1b. All twelve
runs used Python 3.12.16, SQLite 3.55.0 and SQLGlot 30.41.0. Each started
from a new installed environment, empty application store and read-only
copy of the database with names, DDL and values intact. Eligible examples
were enabled on both public databases. The evaluator checked distinct
identities, source fingerprints, installed package files and empty
approval histories.

An agent graded shuffled new prose without build labels. Identical text
on the same binding reused its rating. A human domain owner did not
adjudicate these scores. The [intermediate build scores](intermediate.csv)
are separate. These databases informed the changes. Three repetitions on
familiar schemas do not establish general accuracy, and overlapping model
requests limit timing comparisons.
