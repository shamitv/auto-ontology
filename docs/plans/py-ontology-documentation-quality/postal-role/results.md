<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen results for billing postal codes

[Cause and fix](investigation.md) · [Builds and procedure](validation.md) · [Scoring rules](../benchmark.md) · [Previous comparison](../recipient-role/results.md)

**The revised wheel documented `Invoice.BillingPostalCode` correctly
in all three fresh Chinook runs.** The three controls also passed.
The intermittent failure did not recur naturally. The [controlled
replays](postal-replay.csv) show what the fix changes when Qwen
actually leaves a role unclear.

| Historical billing cases | Control | Revised |
| --- | ---: | ---: |
| Clear descriptions preserved | 35/35 | 35/35 |
| Unresolved definitions corrected | 0/4 | 4/4 |
| Vague but previously accepted definitions corrected | 0/3 | 3/3 |

The revised package asked Qwen to verify one correction for each of
the seven misses. Qwen accepted “Postal code for the billing address.”
each time. The package requested no extra votes for the 35 clear billing and 42
clear shipping definitions. Three [synthetic parcel cases](investigation.md#controlled-replays)
also passed with examples disabled. These tests replayed historical
wording and controlled first decisions. They measure the correction
path, without estimating how often a model will make the original error.

## Fresh comparison

We ran three paired comparisons on each source using the installed
control and revised wheels. All 12 runs had independent environments,
catalogs and read-only SQLite copies. Original names, DDL and typed rows
matched the reference databases. We checked the identities against one
another and 125 earlier captures. Qwen4-35B-A3B-Uncensored-NVFP4 generated
and reviewed definitions. New wording was graded with build labels hidden.

The [postal checks](postal-checks.csv) bind each draft and verdict to
the saved proposal before owner actions. The revised billing proposals
were as follows.

| Pair | Reviewed definition |
| --- | --- |
| 1 | Billing postal code associated with the invoice. |
| 2 | Inferred billing postal code associated with the invoice. |
| 3 | Postal code associated with the billing address on the invoice. |

The original author message hash for each qualified field matched across
both wheels. Each field passed on the first review. All 30 unqualified
base postal fields also received reviewed proposals. Restricted evidence
contained no postal values.

The [fixed definition set](definitions.csv) has nine primary and
fourteen additional checks per database. We kept the billing field
separate because it is outside the original 23. Northwind's shipping
postal code is already in the set. Each cell shows control → revised.

| Check | Pair 1 | Pair 2 | Pair 3 | Total |
| --- | ---: | ---: | ---: | ---: |
| Chinook billing postal role | 1 → 1 | 1 → 1 | 1 → 1 | 3 → 3 of 3 |
| Chinook reviewed definitions | 23 → 23 | 23 → 23 | 23 → 23 | 69 → 69 of 69 |
| Chinook base coverage | 75 → 75 | 75 → 75 | 75 → 75 | 225 → 225 of 225 |
| Northwind shipping postal role | 1 → 1 | 1 → 1 | 1 → 1 | 3 → 3 of 3 |
| Northwind reviewed definitions | 23 → 23 | 22 → 23 | 23 → 23 | 68 → 69 of 69 |
| Northwind base coverage | 101 → 101 | 101 → 101 | 101 → 101 | 303 → 303 of 303 |
| Northwind view row meanings | 16 → 16 | 16 → 16 | 16 → 16 | 48 → 48 of 48 |
| Northwind view field meanings | 102 → 102 | 100 → 102 | 102 → 102 | 304 → 306 of 306 |
| Northwind view lineage | 102 → 102 | 102 → 102 | 102 → 102 | 306 → 306 of 306 |

[Coverage](tables.csv) was complete on both builds. All 137 prior
passes in the fixed set were retained. The only change was the second
Northwind control's definition of `Products.Discontinued`. It described
a product as no longer actively stocked, which adds a stocking policy.
Two [direct projections](views.csv) repeated it in Alphabetical list of
products and Products by Category. Both were clear in the revised run.

That separate source field remains vulnerable to a misleading draft.
We reconstructed its author request on both wheels and matched the same
message SHA-256 in all six Northwind captures,
`4c691c01197bbc2f939585bf27199fc13fdc1c28c71768a771a00d671ac74bec`.
The later review messages varied. The postal change does not address
product lifecycle or stock policies.

## What the owner sees

Automatic catalog wording precedes dictionary review. The fixes apply
to pending dictionary proposals. An owner still chooses what to publish.

| Initial catalog definitions | Pair 1 | Pair 2 | Pair 3 | Total |
| --- | ---: | ---: | ---: | ---: |
| Chinook | 10 → 9 | 5 → 11 | 9 → 9 | 24 → 29 of 69 |
| Northwind | 11 → 11 | 9 → 10 | 11 → 10 | 31 → 31 of 69 |

All required [glossary checks](concepts.csv) passed. Each build covered
18 Chinook roles with 24 paths and 24 Northwind roles with 30 paths.
There were no negative [linked concept votes](link-review.csv).
The [recipient](recipient-checks.csv), [inventory](stock-checks.csv),
[Customer and Region](target-checks.csv) and [supplemental role](additional-roles.csv)
checks passed throughout.

All [24 export checkpoints](exports.csv) passed before and after the
prescribed owner decisions. The exports preserved the 11 declared
Chinook relationships, the 13 declared Northwind relationships and each
catalog's nine or ten inferred view links. A link between the company
names projected by Sales Totals by Amount and Quarterly Orders was
absent from the third Northwind control. The owner scenario did not
publish the billing postal proposal.

Offline Apache Ossie conversion still treats all fields as facts,
omits two Northwind binary type annotations and loses glossary extensions.
The export checks found no unreported losses. There was no live
Snowflake deployment or PyPI upload.

## Runtime

The [run ledger](runs.csv) records calls, token use and timings. Values
are medians with observed ranges in parentheses. The two builds ran
in blocks on shared inference hardware. Three repetitions provide
limited evidence about performance.

| Per run | Chinook control | Chinook revised | Northwind control | Northwind revised |
| --- | ---: | ---: | ---: | ---: |
| Dictionary calls | 43 (43–46) | 44 (42–45) | 92 (92–93) | 93 (91–97) |
| Dictionary tokens | 79,039 (79,032–85,273) | 81,033 (77,173–83,307) | 153,272 (153,009–159,702) | 157,769 (152,019–164,799) |
| Query ready, seconds | 144 (135–146) | 143 (134–147) | 268 (264–269) | 268 (264–269) |
| Dictionary complete from start, seconds | 188 (180–190) | 186 (179–189) | 314 (310–315) | 314 (310–318) |
