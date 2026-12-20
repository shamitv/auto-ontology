<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen results for glossary review and table descriptions

[Causes and fixes](investigation.md) · [Builds and verification](validation.md) · [Original benchmark](../benchmark.md) · [Previous report](../follow-up/results.md)

**Both requested table descriptions passed in all three final runs.**
The original calculated glossary entry also passed every time. Across
Northwind, Qwen declined eight linked drafts in the controls and none in
the final runs. Chinook still had one inconsistent vote on the separate
Customer glossary concept. One other Northwind field lost detail once.

The results compare the last verified wheel with the final wheel at
`fa68aa53`. Each pair used new read-only SQLite copies, instances,
virtual environments and catalogs. Names, DDL and data were intact.
The two databases ran concurrently. Scores below cover all 12 runs
of those two wheels, before owner decisions. We retained the [first](intermediate.csv)
and [second](second-build.csv) development builds separately.

## What a reader sees

| Supplemental check | Before | After | Example from the final wheel |
| --- | ---: | ---: | --- |
| Northwind Shippers | 1/3 | 3/3 | “A shipping company used to deliver orders.” |
| Chinook Customer | 0/3 | 3/3 | “One customer with an assigned support rep.” |
| Northwind Categories | 3/3 | 3/3 | The category groups product records. |
| Chinook Album.ArtistId | 3/3 | 3/3 | The credit can describe a nonmusical association. |

Two controls described a shipper as grouping orders. The third explained
delivery. Both final wordings identify the company as the carrier. All
three cite the verified `Orders.ShipVia` relationship.

All controls described a customer as grouping invoices. In all three
final runs, the first draft failed local checks. An independent review
accepted the short assignment derived from the checked
`Customer.SupportRepId` relationship to Employee. No sentence says who
initiates an invoice. See the [blind ratings](additional-roles.csv) and
[all table descriptions](tables.csv).

## Glossary review

The original miss was **Order Details Extended.ExtendedPrice**. It
passed in all three fresh controls and all three final runs. The new
ordering always puts the calculation third in its six-item batch. In
the [separate position experiment](investigation.md#separate-position-experiment)
on the earlier failed input, the old review accepted it in four of six
positions. The revised review accepted it in all six. The fresh controls
alone would not have exposed this difference.

| Check across three runs | Control | Final |
| --- | ---: | ---: |
| Northwind required glossary roles | 24/24 | 24/24 |
| Chinook required glossary roles | 18/18 | 18/18 |
| Northwind negative votes on linked concepts | 8/218 | 0/220 |
| Chinook negative votes on linked concepts | 1/54 | 1/54 |
| Northwind reviewed concepts, including unlinked entries | 306/317 | 316/319 |
| Chinook reviewed concepts, including unlinked entries | 110/111 | 110/111 |

The [vote ledger](link-review.csv) gives the rejected drafts, separate
owner questions, role citations and a batch hash for the selected
concept in each database. Counts vary with the inferred view links.
Reviewed status measures acceptance. Only the fixed [glossary role and
path checks](concepts.csv) measure the selected meanings independently.
Every run verified the 10 required Northwind paths or eight required
Chinook paths. No false paths or stale approvals were found.

**One residual inconsistency.** The Customer table definition and the
Customer glossary concept have separate verdicts. The latter was
declined in control 1 and final run 2. The three final glossary requests
had identical message hashes, including the same two slots and evidence.
Qwen accepted the Customer concept twice and declined it once, even at
temperature zero. This was an explicit negative vote. The package left
it unresolved and kept the reviewed table description. This concept is
outside the six required Chinook glossary roles.

## Definition and view checks

Each cell shows control → final. The 23 fixed base checks and the
supplemental wording checks use separate denominators. Coverage counts
reviewed proposals, including reviewed text that failed the wording test.

| Check | Pair 1 | Pair 2 | Pair 3 |
| --- | ---: | ---: | ---: |
| Chinook primary / 9 | 9 → 9 | 9 → 9 | 9 → 9 |
| Chinook additional / 14 | 14 → 14 | 14 → 14 | 14 → 14 |
| Chinook coverage / 75 | 75 → 74 | 74 → 75 | 75 → 75 |
| Northwind primary / 9 | 9 → 8 | 9 → 9 | 9 → 9 |
| Northwind additional / 14 | 13 → 13 | 13 → 13 | 13 → 13 |
| Northwind coverage / 101 | 100 → 100 | 100 → 100 | 100 → 100 |
| Northwind view rows / 16 | 16 → 16 | 16 → 16 | 16 → 16 |
| Northwind view fields / 102 | 102 → 102 | 102 → 102 | 102 → 102 |
| Northwind view lineage / 102 | 102 → 102 | 102 → 102 | 102 → 102 |

- **Customers.Region** lost a pass in the first Northwind pair. The
  reviewer shortened the definition to “Region of the customer.”
  It no longer explains a geographic subdivision of the address.
  The initial author request had the same hash in all six Northwind
  runs. The next two final descriptions retained the geographic meaning.
  The fixed Northwind score fell from 66/69 to 65/69.
- **Products.UnitsOnOrder** remains an owner question in every Northwind
  run. The evidence distinguishes this quantity from stock on hand but
  cannot establish whether it refers to incoming supply or outgoing demand.
- **Invoice.BillingPostalCode** was unresolved once per wheel, in
  different pairs. It lies outside the fixed Chinook list, which stayed
  at 69/69. Chinook has no views.

See [the individual definitions](definitions.csv) for both catalog and
reviewed wording and [the view checks](views.csv) for all 708 judgments.

## Owner workflow, exports and cost

The owner decision and readback checks passed for every run. All
[24 export checkpoints](exports.csv) passed before and after decisions,
including fresh-store imports and offline Apache Ossie conversion.
Chinook retained 11 objects, 64 fields and 11 declared relationships.
Northwind retained 29 objects, 190 fields and 13 declared relationships.
Each export preserved its own catalog's nine or ten inferred Northwind
view links. The varying link joined company-name projections in Sales
Totals by Amount and Quarterly Orders.

Offline Cortex conversion still classifies all fields as facts, omits
two Northwind binary type annotations and loses glossary extensions.
The comparison did not deploy to Snowflake or publish to PyPI.

The [run ledger](runs.csv) records usage, statuses and times. Median
dictionary calls stayed at 45 for Chinook and went from 96 to 94 for
Northwind. Median dictionary token counts went from 80,725 to 81,458
and from 163,445 to 160,103 respectively. Three repetitions with shared
model capacity cannot establish a general performance or error rate.
