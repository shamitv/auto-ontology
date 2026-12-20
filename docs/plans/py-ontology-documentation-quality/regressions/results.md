<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Northwind documentation fixes tested on two intact SQLite databases

[Investigation](investigation.md) · [Builds and verification](validation.md) · [Original study](../results.md) · [Scoring protocol](../benchmark.md)

**The revised package passed all nine primary Northwind checks in each
of three fresh comparisons, up from six.** It also explained all 102
view fields in each repetition, up from 92. The same Qwen model produced
both sets of descriptions. Better evidence, narrower claims and a second
check on contradictory reviews resolved the recurring failures here.
The [additional checks](definitions.csv) still have gaps.

## Changes a reader would see

| Northwind entry | Control | Revised | Evidence |
| --- | --- | --- | --- |
| `Products.QuantityPerUnit` | Repeated “quantity of product per unit” | “Description of the contents of one unit by count or size.” | 70 distinct descriptions across 77 records. Text profiles now retain the pattern when the list of distinct values is too large. |
| `Orders.ShipAddress` | Assumed a street address | Identifies the shipping destination | Nine addresses are PO boxes. The model receives no address values. |
| `Orders.ShippedDate` | Treated missing dates as orders awaiting shipment | “Calendar date the order was shipped. Some rows in this snapshot have no value here.” | All 809 recorded dates have a midnight component. The other 21 rows cannot establish shipment status. |
| `Orders` and `Products` | Withheld both table definitions in all three controls | One order groups lines. A product has an observed category and supplier. | All 830 orders have lines, 693 have several. All 77 products match both parents across only 49 distinct pairs. The references are nullable in the DDL. |
| `Invoices.Discount` | “Value of Order Details.Discount on the selected record.” | Explains that the line calculation uses a fractional discount and names the source column | The view multiplies by one minus the discount. |

The package verifies an interpretation again before carrying it into
a direct projection. It stops at calculations, grouping and duplicate
elimination. Each run recovered two descriptions each for pack contents,
discount, freight and ship-to name, one for the carrier and one for the
label distinguishing the two sources in a union. All 16 view row checks
and all 102 structured field lineage checks passed in both builds. A field
can pass with a precise source reference when that reference is sufficient
to explain its role. A perfect view score does not certify every business
description in the underlying tables.

All six Northwind runs distinguished the product price from the line
price. Of 2,155 joined lines, 1,497 matched and 658 differed. None
were excluded. Every product had at least one difference. The line-item
definition that went missing once in the original study passed in all six
fresh runs, so these pairs cannot establish how often that failure recurs.

## Paired results

Each cell shows control → revised. Coverage counts reviewed table and
column proposals. Quality counts useful, accurate definitions on two
fixed lists. Missing, vague, unsupported or unresolved proposals score
zero. All scores precede owner actions. There are no views in Chinook.

| Database and measure | Pair 1 | Pair 2 | Pair 3 | Median (range when variable) | Paired change |
| --- | ---: | ---: | ---: | --- | --- |
| Northwind coverage / 101 | 98 → 100 | 97 → 100 | 98 → 99 | 98 (97–98) → 100 (99–100) | +2, +3, +1 |
| Northwind primary / 9 | 6 → 9 | 6 → 9 | 6 → 9 | 6 → 9 | +3, +3, +3 |
| Northwind additional / 14 | 13 → 13 | 12 → 13 | 13 → 12 | 13 (12–13) → 13 (12–13) | 0, +1, −1 |
| Northwind view rows / 16 | 16 → 16 | 16 → 16 | 16 → 16 | 16 → 16 | 0, 0, 0 |
| Northwind view wording / 102 | 92 → 102 | 92 → 102 | 92 → 102 | 92 → 102 | +10, +10, +10 |
| Northwind view lineage / 102 | 102 → 102 | 102 → 102 | 102 → 102 | 102 → 102 | 0, 0, 0 |
| Chinook coverage / 75 | 74 → 75 | 74 → 75 | 75 → 74 | 74 (74–75) → 75 (74–75) | +1, +1, −1 |
| Chinook primary / 9 | 8 → 9 | 8 → 9 | 8 → 7 | 8 → 9 (7–9) | +1, +1, −1 |
| Chinook additional / 14 | 14 → 14 | 14 → 14 | 14 → 14 | 14 → 14 | 0, 0, 0 |

| Same target within each pair | Gained | Retained | Lost | Missed by both |
| --- | ---: | ---: | ---: | ---: |
| Northwind primary | 9 | 18 | 0 | 0 |
| Northwind additional | 1 | 37 | 1 | 3 |
| Northwind view rows | 0 | 48 | 0 | 0 |
| Northwind view fields | 30 | 276 | 0 | 0 |
| Chinook primary | 2 | 23 | 1 | 1 |
| Chinook additional | 0 | 42 | 0 | 0 |

Before automatic documentation, the compiled catalog covered 86/101
Northwind and 63/75 Chinook entries every time. The initial text varied
between runs. Northwind primary scores were 5, 6, 4 → 5, 7, 5 and
additional scores were 6, 7, 4 → 7, 6, 6. Chinook scored 3, 1, 3 →
3, 2, 2 and 7, 4, 5 → 4, 6, 3 respectively. The [definition records](definitions.csv)
separate that text from the proposals the owner can review.

## What still needs review

1. **Inventory direction.** Both builds left `Products.UnitsOnOrder`
   unresolved in every run. Confirm with the owner whether the number
   represents incoming supply or outgoing demand. All three revised
   Northwind jobs therefore have partial status even when no other
   definitions were withheld.
2. **Business qualifiers.** Pair 2 recovered the employee honorific.
   Pair 3 reduced `Customers.CompanyName` to the name of the customer.
   The longer phrase “recorded on this customer record” escaped the
   check for a bare name. It leaves the organization and contact ambiguous.
3. **Table descriptions beyond the scored subset.** Northwind table
   coverage rose from 32/39 to 38/39. The controls also withheld
   `Customers` in pair 2. The revised build weakened `Categories`.
   In pairs 1 and 2 its fallback used the first qualifying child, a
   filtered 69-row view, producing “One category grouping related
   alphabetical list of product records.” The original product grouping
   was clearer. Pair 3 withheld the table after review challenged a
   qualifier. Prefer a direct base-table relationship when several
   children qualify. The [table records](tables.csv) include every
   table, its field coverage and any reason for withholding it.
4. **Chinook scope.** The revised build recovered `Artist` twice and
   covered file size across media in every run. In pair 3 the control
   repeated the album label and the revision called it a music collection.
   Both missed the broader role that includes video seasons. The revision
   also withheld `Employee.Address` after an unsupported subtype.
   A separate spot check found “performing artist” for `Album.ArtistId`
   in the same run. The key establishes a credit or association. The
   source includes 211 video tracks across ten season albums whose titles
   start with a linked show name. That spot check did not change the score.

## Glossary, decisions and export

Both builds passed all six selected Chinook concept roles and eight
supporting paths, and all eight Northwind roles and ten supporting paths
in every run. The evaluator verified the endpoints and directions of
22 proposed paths per Chinook run and 142 per Northwind run. Some links
still awaited owner review. Revised Northwind concept drafts awaiting
clarification fell from 3, 5, 5 to 3, 2, 3. Chinook went from 1, 1, 0
to 1, 0, 0. See [concepts and decision outcomes](concepts.csv).

All twelve instances passed the four scripted field actions, concept
approval, rejection, editing, restoration and viewer readback. The
[24 export checkpoints](exports.csv) passed before and after decisions,
including reimports into isolated stores. Native YAML, Apache Ossie
and offline Cortex conversion preserved the same structure.

| Source | Objects including views | Fields | Primary keys | Declared foreign keys | Inferred view links |
| --- | ---: | ---: | ---: | ---: | ---: |
| Northwind | 29 | 190 | 13 | 13 | 10 |
| Chinook | 11 | 64 | 11 | 11 | 0 |

Two Northwind keys have no child rows. Seventeen pending suggestions
remained separate. The converter still assigns all fields to facts, omits
two Northwind binary type annotations and drops the glossary extensions.
No live Snowflake deployment was tested. Owners should check dimensions,
types and measures before deploying a converted model.

## Cost and interpretation

Medians include the observed ranges. Durations are seconds. The
[run records](runs.csv) include per-stage usage, retries and elapsed times.

| Measure | Control | Revised |
| --- | ---: | ---: |
| Northwind drafting and review calls | 91 (90–92) | 97 (95–99) |
| Northwind drafting and review tokens | 140,460 (139,563–141,098) | 167,334 (160,512–174,905) |
| Northwind active drafting | 47.6 (43.9–49.6) | 48.9 (47.3–50.0) |
| Northwind start to completion of proposals | 319.1 (265.9–328.5) | 322.3 (236.0–325.6) |
| Chinook drafting and review calls | 43 (42–43) | 45 (42–45) |
| Chinook drafting and review tokens | 74,756 (74,583–76,801) | 80,688 (75,662–81,409) |
| Chinook active drafting | 38.4 (23.8–43.8) | 39.2 (30.8–47.9) |
| Chinook start to completion of proposals | 189.2 (85.3–189.4) | 185.3 (148.2–192.7) |

Median token usage rose 19.1% on Northwind and 7.9% on Chinook.
Overlapping runs shared model services and the controls preceded the
scored revision. Timing differences cannot isolate package performance.

### Method and limits

The control was the previous study's revised wheel. All 12 captures
used a fresh installed package, new application store and new read-only
SQLite copy. The evaluator checked installed files, distinct run and
database identities, empty approval histories, full schema and typed
values. Both arms kept names, keys, constraints, indexes and view SQL.
They used Qwen4-35B-A3B-Uncensored-NVFP4 for generation and review,
with eligible examples enabled on both public sources. The environments
used Python 3.12.16, SQLite 3.55.0 and SQLGlot 30.41.0. Offline conversion
used apache-ossie-snowflake 0.2.0.dev0 at
`20af762ca6d1dc73a4691d020b24df2729cd12b7`.

An agent scored shuffled new text with build labels hidden. Identical
text for the same target reused its rating. No domain owner adjudicated
these judgments. The [view records](views.csv) include wording and the
separate SQL checks. Published descriptions normalize punctuation and
omit literal examples. Raw captures remain private.

The [validation record](validation.md) identifies the wheels, order
changes and excluded diagnostic builds. These schemas helped guide the
fixes. The results measure repeatability on familiar sources. They
cannot establish accuracy on an unseen database.
