<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen results for inventory direction

[Cause and evidence](investigation.md) · [Build and procedure](validation.md) · [Previous comparison](../consistent-review/results.md) · [Original scoring rules](../benchmark.md)

**The reviewed definition of `Products.UnitsOnOrder` passed in all
three revised runs, up from zero in three controls.** Qwen classified
the likely direction as inbound and the wording as qualified each time.
The base glossary concept and the direct view projection preserved the
interpretation. The same definition appeared in all three runs.

> Quantity on order for this item, likely for inventory replenishment.
> It is separate from stock on hand and does not establish sales volume.

This remains an inference for the owner to review. The evidence shows
a verified supply relationship and a strong pattern across shortages.
All 17 positive balances appeared below the reorder threshold. Adding
the balance would cover 16 of those 17 shortfalls. The data cannot
prove that an order was placed, that stock will arrive or that the
business uses a particular replenishment policy.

The [inventory checks](stock-checks.csv) record the SQL comparisons,
model assessments, owner note and downstream wording. The package only
proposes this role when both the local checks and independent assessment
support it. See the [synthetic warehouse and counterexamples](investigation.md#checks-outside-the-scored-comparisons)
for cases that stayed open.

## Before and after

We ran three fresh pairs per database with the installed wheels at
`6fd36e32` and `add271a1`. Every run used an independent environment,
catalog and read-only copy with original names, DDL and data. We
verified all 12 identities against one another and 99 previous captures.
Qwen4-35B-A3B-Uncensored-NVFP4 generated and reviewed the documentation.
We scored proposals before owner decisions, with build labels hidden for
new wording. Each cell gives control → revised.

| Check | Pair 1 | Pair 2 | Pair 3 | All three |
| --- | ---: | ---: | ---: | ---: |
| Northwind inventory definition | 0 → 1 | 0 → 1 | 0 → 1 | 0 → 3 of 3 |
| Northwind reviewed definition quality | 22 → 22 | 22 → 23 | 22 → 23 | 66 → 68 of 69 |
| Northwind base coverage | 100 → 101 | 100 → 101 | 100 → 101 | 300 → 303 of 303 |
| Northwind view row meanings | 16 → 16 | 16 → 16 | 16 → 16 | 48 → 48 of 48 |
| Northwind view field meanings | 102 → 100 | 102 → 102 | 102 → 102 | 306 → 304 of 306 |
| Northwind view lineage | 102 → 102 | 102 → 102 | 102 → 102 | 306 → 306 of 306 |
| Chinook reviewed definition quality | 23 → 23 | 23 → 23 | 23 → 23 | 69 → 69 of 69 |
| Chinook base coverage | 75 → 75 | 75 → 75 | 75 → 75 | 225 → 225 of 225 |

All six revised documentation runs completed with no unresolved fields.
[Coverage](tables.csv) counts reviewed proposals. The [fixed wording
checks](definitions.csv) independently assess nine primary and fourteen
additional definitions in each database. Full coverage can include
inadequate prose.

**One regression.** In the first revised run, `Orders.ShipName` became
“Name under which the shipment was sent.” That phrase can refer to the
sender and fails to identify the recipient. Both `Invoices.ShipName`
and `Orders Qry.ShipName` inherited it. These account for both lost
[view wording checks](views.csv). All controls and the other two revised
runs used “Name of the recipient at the shipping address.”

We reconstructed the specific author batch containing this field from
each installation and matched it to the request logs. Its message
SHA-256 was identical in all six runs,
`136c5a3786f2b7131f800f8e757bf6889668c4326e239c538fa3ffebfe1a4d51`.
The subsequent review requests varied. The evidence does not isolate
which stage caused the weak wording. The inventory change leaves this
separate issue open.

## What the owner sees

The initial catalog and the reviewed dictionary are separate stages.
The initial catalog still asserted an unverified supplier order and
receipt or delivery status for the inventory quantity in all six runs.
The revised proposal corrects that claim. The owner must apply a
proposal to update the published description.

| Initial catalog checks | Pair 1 | Pair 2 | Pair 3 | All three |
| --- | ---: | ---: | ---: | ---: |
| Northwind | 10 → 10 | 10 → 9 | 10 → 12 | 30 → 31 of 69 |
| Chinook | 9 → 5 | 7 → 6 | 9 → 6 | 25 → 17 of 69 |

The drop in initial Chinook scores included weaker state, playlist key,
billing and price descriptions. None remained a miss after dictionary
review. The change affects the later documentation pass. These small
samples do not establish a causal change in initial generation quality.

All [required glossary checks](concepts.csv) passed on both wheels.
Across three repetitions these cover 24 Northwind roles with 30 paths
and 18 Chinook roles with 24 paths. No linked draft received a negative
[vote](link-review.csv). The base inventory concept has only a physical
anchor. It uses the independent field assessment. The projection also
has a derivation link with a separate review. No supplier association
was added to the quantity as a join path.

The [Customer and Region checks](target-checks.csv) and all four
[supplemental descriptions](additional-roles.csv) passed throughout.

## Exports and cost

All owner workflows and [24 export checkpoints](exports.csv) passed.
Chinook retained all 11 declared relationships. Northwind retained
all 13 and each catalog's nine or ten inferred view links. The variable
link joined the company-name projections in Sales Totals by Amount and
Quarterly Orders. The prescribed owner decisions did not publish the
new inventory proposal. These checks demonstrate preservation of the
chosen catalog and approvals.

Offline Apache Ossie conversion still classifies all fields as facts,
omits two Northwind binary type annotations and drops glossary
extensions. We did not deploy to Snowflake or publish to PyPI.

The [run ledger](runs.csv) shows median dictionary calls moving from
95 to 93 on Northwind and staying at 43 on Chinook. Median dictionary
token counts went from 163,330 to 155,967 and from 78,979 to 79,170
respectively. Shared inference capacity, run order and three repetitions
limit performance comparisons.
