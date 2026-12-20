<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen results for delivery recipients

[Root cause and controlled replays](investigation.md) · [Builds and procedure](validation.md) · [Scoring rules](../benchmark.md) · [Previous results](../stock-direction/results.md)

**The final wheel identified the recipient in all three fresh Northwind
runs.** The definition of `Orders.ShipName` was identical each time.

> Name of the recipient at the delivery address.

Both `Invoices.ShipName` and `Orders Qry.ShipName` retained the definition
and cited the correct source in all six projections. The [recipient
checks](recipient-checks.csv) trace each author draft, review vote,
saved proposal and direct projection. The reviewer accepted all three
first drafts. The package treats the role as an inference pending owner
approval. It makes no claim that the recipient is the customer, carrier
or a particular person.

**What changed despite a tie.** All three fresh controls also passed.
The previous intermittent failure did not recur naturally. To reproduce
it, we supplied the ambiguous draft “Name under which the shipment was
sent.” together with an accepting first verdict. The old package kept it
in six of six replays. The final package blocked it in six of six, and
Qwen verified the replacement each time. These were separate
[controlled tests](investigation.md#controlled-tests-outside-the-scored-runs)
on Northwind and an unrelated parcel schema. They demonstrate a change
in validation, without establishing a change in the model's error rate.

## Three comparisons with intact names and DDL

We used Qwen4-35B-A3B-Uncensored-NVFP4 for generation and review. Each
comparison used two fresh installations per source, one control and one
final wheel. All 12 scored runs had independent environments, stores,
catalog identities and read-only source copies. We verified schema and
typed rows against each reference. The [intermediate build](investigation.md#the-adjacent-address-failure-in-the-intermediate-wheel)
had a separate pair of runs. Its address miss prompted the final retry
change. Each cell below shows control → final.

| Check | Pair 1 | Pair 2 | Pair 3 | Total |
| --- | ---: | ---: | ---: | ---: |
| Northwind recipient | 1 → 1 | 1 → 1 | 1 → 1 | 3 → 3 of 3 |
| Northwind recipient projections | 2 → 2 | 2 → 2 | 2 → 2 | 6 → 6 of 6 |
| Northwind reviewed definitions | 23 → 23 | 23 → 23 | 23 → 23 | 69 → 69 of 69 |
| Northwind base coverage | 101 → 101 | 101 → 101 | 101 → 101 | 303 → 303 of 303 |
| Northwind view row meanings | 16 → 16 | 16 → 16 | 16 → 16 | 48 → 48 of 48 |
| Northwind view field meanings | 102 → 102 | 102 → 102 | 102 → 102 | 306 → 306 of 306 |
| Northwind view lineage | 102 → 102 | 102 → 102 | 102 → 102 | 306 → 306 of 306 |
| Chinook reviewed definitions | 22 → 23 | 23 → 23 | 23 → 23 | 68 → 69 of 69 |
| Chinook base coverage | 71 → 74 | 75 → 75 | 75 → 75 | 221 → 224 of 225 |

The [fixed quality checks](definitions.csv) cover nine primary and
fourteen additional definitions per database. They include both
`Orders.ShipName` and `Orders.ShipAddress`. The final wheel retained all
137 previously passing checks and recovered `Customer.Company` in the
first Chinook pair. There were no persistent misses or losses in this
set. [View checks](views.csv) score prose separately from lineage.

**Remaining coverage gap.** [Base coverage](tables.csv) counts every
reviewed table or column. On the first Chinook control, Qwen left four
restricted Customer fields unresolved, including Company. On the first
final run it left `Invoice.BillingPostalCode` unresolved. That field is
outside the 23 graded definitions and was reviewed in both later runs.
We reconstructed its author batch on both installed wheels. Its message
hash was identical across all six captures,
`e0c5751ac74762a456cbc964957bb9b33ba1711ad0a9d1a4df2232de19845efc`.
The review messages differed. These observations do not establish
a causal effect of the recipient change on Chinook.

## Catalog, glossary and export

The initial catalog precedes the dictionary review. Its definition
scores remained substantially lower. The owner must apply a proposal
before it replaces the catalog description.

| Initial catalog | Pair 1 | Pair 2 | Pair 3 | Total |
| --- | ---: | ---: | ---: | ---: |
| Northwind | 10 → 10 | 10 → 12 | 11 → 9 | 31 → 31 of 69 |
| Chinook | 9 → 5 | 8 → 10 | 6 → 7 | 23 → 22 of 69 |

All required [glossary checks](concepts.csv) passed on both wheels.
Each arm included 24 Northwind roles with 30 paths and 18 Chinook roles
with 24 paths. No [linked concept vote](link-review.csv) was negative.
The [inventory inference and caution](stock-checks.csv), [Customer and
Region checks](target-checks.csv) and [supplemental roles](additional-roles.csv)
passed throughout.

All [24 export checkpoints](exports.csv) passed before and after the
specified owner actions. Each export retained all 11 declared Chinook
relationships or all 13 Northwind relationships and ten inferred view
links. The owner scenario did not publish the recipient proposal.
Offline Apache Ossie conversion still represents all fields as facts,
omits two Northwind binary type annotations and loses glossary extensions.
The export checks found no unreported losses. We did not deploy to
Snowflake or publish to PyPI.

## Runtime

The [run ledger](runs.csv) records calls, tokens and timings. Each
entry below is the median with the observed range in parentheses.

| Per run | Northwind control | Northwind final | Chinook control | Chinook final |
| --- | ---: | ---: | ---: | ---: |
| Dictionary calls | 96 (95–98) | 92 (89–94) | 43 (43–44) | 44 (43–44) |
| Dictionary tokens | 167,210 (159,324–167,477) | 154,599 (146,774–161,284) | 79,054 (78,965–80,882) | 81,273 (79,443–81,765) |
| Query ready, seconds | 280 (255–761) | 279 (275–280) | 156 (128–612) | 153 (150–155) |
| Dictionary complete from start, seconds | 329 (301–810) | 325 (321–344) | 195 (170–667) | 195 (192–195) |

The shared model slowed substantially during the third control. With
three repetitions per source and the builds run in blocks, these
timings are descriptive. They do not demonstrate a speedup.
