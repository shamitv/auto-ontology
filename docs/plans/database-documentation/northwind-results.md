<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Do the Chinook documentation improvements transfer to Northwind?

**20 December 2026 · Qwen · Three independent pairs on unmasked SQLite sources**

[All 303 comparisons](northwind-comparison.csv) · [Six run summaries](northwind-runs.csv) · [Evaluation protocol](northwind-benchmark.md) · [Chinook results](recovery-results.md)

**The optional documentation pass helped on Northwind, but the latest
changes did not improve on the previous wheel.** On the primary checks,
the revised wheel went from 13/27 at ordinary compilation to 19/27 after
the dictionary pass. The older wheel went from 12/27 to 21/27. The
revised wheel left more definitions blank and took longer. The results
support keeping owner review in place.

| Pair | Automatic primary (of 9) | Reviewed primary (of 9) | Reviewed additional (of 14) | Reviewed definitions (of 101) |
| --- | --- | --- | --- | --- |
| 1 | 4 → 4 | 6 → 6 | 13 → 12 | 101 → 95 |
| 2 | 5 → 4 | 7 → 7 | 12 → 12 | 100 → 99 |
| 3 | 3 → 5 | 8 → 6 | 13 → 13 | 100 → 97 |
| **Total** | **12 → 13 / 27** | **21 → 19 / 27** | **38 → 37 / 42** | **301 → 291 / 303** |

The arrows compare the **control (dictionary-5) → revised wheel
(dictionary-6)**. The automatic and reviewed columns are separate
measurements. A withheld proposal scores zero even if an older catalog
description is available. Each arm covers 39 table descriptions and
264 column descriptions. The control returned 38 and 263, respectively.
The revised wheel returned 36 and 255. All reviewed proposals cited
their own binding. A citation alone cannot prove the interpretation.

## What transferred

- The revised wheel supplied a carrier role for `Orders.ShipVia` in
  every run. This field had no catalog text after ordinary compilation.
  It also consistently explained order-line grain, per-unit line price,
  product pack size, optional managers and the employee–territory pairing.
- The ordinary catalog narrowed customer regions to codes. All reviewed
  proposals allowed geographic subdivisions such as names and abbreviations.
- All revised runs supplied an employee description. The control withheld
  one. Two revised runs used a locally suggested self-reference role on
  retry. Qwen rewrote both into reviewed staff descriptions.
- Northwind has no comparable byte-size field. Its packaging descriptions
  test a different problem. These runs provide no direct evidence about
  transfer of the byte-size fix.

## Where the revised wheel fell short

| Check | Passed before → after | What failed |
| --- | --- | --- |
| `Products.UnitPrice` | 1/3 → 0/3 | All three new descriptions called it the price charged. The control's third reviewer removed that claim. |
| `Order Details.Discount` | 0/3 → 0/3 | All six initial catalogs identified a fraction. Every reviewed proposal left the reader guessing whether it was a rate or an amount. |
| `Orders.ShipAddress` | 2/3 → 1/3 | Nine orders use a post office box. A “street address” excludes those destinations. |
| `Products.UnitsOnOrder` | 0/3 → 0/3 | “Number of units of this product on order” leaves incoming stock ambiguous with customer orders. |
| `Orders.RequiredDate` | 2/3 → 3/3 | The second control treated the word “required” in a date description as an assertion of a database constraint. |
| `Customers.CompanyName` | 3/3 → 2/3 | The revised first run withheld the proposal after two conflicting acceptances. |
| `Orders.ShipName` | 3/3 → 2/3 | In the revised second run, “Name recorded for the shipment of this order” did not say whose name. |

Across the primary checks, 19 passes held, six cases failed in both
arms and two regressed. Across the additional checks, 36 passes held,
three failed in both, one improved and two regressed. Accepting “on
order” alone as sufficient inventory context would give 41/42 and
40/42 on the additional checks. The direction is unchanged.

For packaging we credited descriptions of the kind of information held,
including counts and sizes, without requiring every value to include
both. We rejected unsupported claims about where the description was
displayed. We counted a shipping charge without a named payer, payment
status or currency as freight. A target date could describe an expected
delivery without claiming it happened.

Outside the checklists, the supplier home-page field sometimes holds
relative file references. Calling every value an online address is too
specific. Some identifiers read awkwardly, for example “this orders
record”. All six bindings in the two empty tables received inferred
descriptions. They describe plausible roles from names. No observed
rows verify those roles.

### Why 12 proposals were withheld

The new [reviewer](../../../py_ontology/documentation/review.py) recorded
nine field gaps and three table gaps. We checked the structured drafts,
decisions and final validation reasons.

| Revised run | Withheld fields | Withheld table |
| --- | --- | --- |
| 1 | `Customers.CompanyName`, `ContactTitle`, `Fax`, `Phone` and `Employees.HomePhone` | `Orders` |
| 2 | `Employees.Notes` | `Orders` |
| 3 | `Customers.ContactTitle`, `Fax` and `Phone` | `Orders` |

All nine field retries received an acceptance with changed text. For
example, the author wrote “Fax number recorded for the customer.”
The reviewer accepted it while substituting “Fax number recorded for
this customer entry.” The protocol requires an unchanged acceptance
or a revision with a reason. This explains the gap even though a reader
would consider those two sentences equivalent.

All three `Orders` retries used a locally derived role. Qwen revised
it each time. The [wording checks](../../../py_ontology/documentation/grounding.py)
then rejected “customer order” as a subtype in run 1 and treated ordinary
coordinated phrases as lists in runs 2 and 3. The control had a similar
list failure on `Employees` in run 3. Suggested wording helps some
records and can still be lost during review. These observations identify
the failing steps. They cannot separate every prompt effect from model
variability.

For the discount, the first control draft said “Discount rate applied
to this order line.” The reviewer removed “rate” because it was inferred
from values. The hidden reference view confirms a fractional multiplier.
In the revised runs the author already omitted the fractional scale.
The dictionary reviewer receives the current draft and evidence. We used
the catalog prose separately for comparison. A useful follow-up is to surface a qualified rate interpretation
and distinguish its evidence from a verified formula.

## Why the price distinction was hard

The line price differs from the product price on **658 of 2,155 lines**.
All 77 products have at least one difference. In isolation, the name
`UnitPrice` fits both roles. The package can check identically named
measures across a verified link, but its
[unit check](../../../py_ontology/documentation/rules.py) treats
`QuantityPerUnit` as a possible unit of measurement for the table.
That column contains 70 different descriptions of packaging. Its
variation suppresses the comparison of product and line prices.

We passed the actual discovered links and the same read-only source to
each wheel's evidence collector. Both omitted the comparison. In a
separate diagnostic we excluded only the packaging column from the
collector's input. Both wheels then reported **1,497 matches and 658
differences**. The scored runs kept every column. This isolates the
missing evidence. It does not prove what Qwen would write with it.

A useful next change would compare units at the level of the individual
measure and its link, keeping incompatible currencies and periods
separate. Where the evidence permits it, surface discrepancies without
guessing the business rule that produced them.

## Discovery and export

The reference has 13 directed foreign keys. **All six runs found the
same 10**, without a reversed or extra active edge. The comparison checked
both endpoint columns and direction. The results were identical in the
automatic catalog, native download and Apache Ossie ZIP.

| Outcome | Evidence |
| --- | --- |
| 10 correct active links | Includes the employee reporting hierarchy, both order-line endpoints and `Orders.ShipVia → Shippers.ShipperID`. |
| 1 missing despite matching values | All 49 values of `EmployeeTerritories.TerritoryID` join to exactly one of 53 territories. They are also all distinct on the assignment side. |
| 2 without child values | `CustomerCustomerDemo` is empty. Nothing in its rows can demonstrate its links to `Customers` or `CustomerDemographics`. |
| 1 unrelated candidate for review | Only 1 of 90 non-null customer postal codes matches a supplier postal code. The suggested link was ineligible for approval and remained inactive. |

The [SQLite discovery check](../../../auto_ontology/semantic/sqlite_evidence.py)
skips child columns whose non-null values are all distinct. This
protects against coincidental matches but also skips a legitimate
assignment field here. In a separate disposable copy we added one more
employee assignment to an existing territory. On this isolated pair
of columns, both wheels then selected the territory key with 50 of 50
matches. The scored runs received no extra rows or nominations.
A reasonable follow-up is to offer a fully matching, same-name
candidate for review when all child values are unique.

### Can a user export the documentation?

**Pending proposals did not change the catalog.** Both native and Ossie
preserved 13 tables, 88 columns and the 10 discovered links. Both had
91 descriptions. The ten blank entries correspond to reference fields.
Only 8 of the 13 concepts had object mappings.
An owner would have to approve proposals to put them into an export.
The scored runs did not perform those approvals.

The offline Cortex converter (`apache-ossie-snowflake 0.2.0.dev0`)
rejected the unquoted source
`sample.main.Order Details` in every ZIP. We repeated conversion in
memory with only that identifier quoted as `sample.main."Order Details"`.
That diagnostic preserved all 13 tables, 88 fields, the 10 links and
the existing descriptions. The converter warned about two opaque types
and dropped nonportable extensions. All fields became facts and there
were no metrics. No live Snowflake object was created. The unmodified
export still needs a quoting fix.

## What we tested

We ran the two **unchanged wheels from the [Chinook study](recovery-results.md)**
on six new sources with new application stores. Both packages report
version 1.4.0. We matched the installed runtime files to their respective
wheels before starting. The same Qwen4-35B-A3B-Uncensored-NVFP4 endpoint
generated and independently reviewed each batch. Embeddings used
nemotron-3-embed-1b. Reranking was off. Public examples were enabled in
the opt-in dictionary pass. No prior catalog, approved links, owner
decisions, imports, vectors or conversations were supplied.

The [reference, rubric and run order](northwind-benchmark.md) were fixed
before reading the generated definitions. We used the
[Northwind SQLite seed](https://github.com/jpwhite3/northwind-SQLite3/blob/4f56e7f5906dfd23b25244c5bfe8fb5da6402efd/src/create.sql)
with 830 orders. Each source was rebuilt with original table and column
names and shuffled column order. The evaluator checked the schema of
each scored file against exactly 13 bare table definitions. There were
no declared types, defaults, keys, constraints, indexes, views, triggers
or other schema objects. All 3,310 rows matched the reference in stored
value and SQLite storage class, including pictures and photos. The two
empty tables stayed empty. Neither the reference nor its views were
available to the model.

| Artifact | SHA-256 |
| --- | --- |
| Control wheel `2a50db4a` | `1ace450431d28004e7ff147005959b126749bd0cb27d19e7960cf9b3b0a072c1` |
| Revised wheel `16b5c896` | `51ebe0459f5fae8e0849d00a3cc748b333eb29e1d50f955dca5b282b5b6d9aa5` |
| Each bare source | `4911c28890d4d0b8675e26fcaa7acb86b96e125ad20aaa394dc590d83b009c42` |

The 9 primary and 14 additional checks are specific to Northwind and
scored separately. They are comparable **between these two wheels**.
Their totals cannot be compared directly to Chinook's different
questions. We reviewed all other descriptions without assigning extra
points. These are judgment calls on one public fixture, without an
independent domain expert. Three repeats expose variation and cannot
establish a general error rate. The public dataset may already be familiar
to the model. A new application store removes prior application knowledge.

### Timing and artifacts

The median time from requesting documentation to readiness rose from
252.6 to 295.6 seconds. The full-run median rose from 384.0 to 429.4
seconds. Dictionary calls increased from 134 to 138 across all three
runs per arm. The worker retried 14 entries on the control and 30 on
the revised wheel. Timing includes model service variability.

The [comparison CSV](northwind-comparison.csv) includes one row for
every table and column per pair. Each side includes the automatic
description, pending proposal, review status, supporting evidence IDs,
feedback and scoring notes. We masked phone, postal and filename examples
in the comparison copies of automatic text after evaluation. No source
values sent to the worker or proposal texts were changed. Unscored
entries have empty score cells. The [run CSV](northwind-runs.csv)
records token usage, elapsed seconds, discovery and conversion status.
`quote_test_directed` reports the diagnostic conversion only.

### Priorities before wider use

1. Fix the acceptance and rewrite protocol and the false rejections of
   ordinary qualifications. Retain validation of all revisions.
2. Distinguish product prices, transaction amounts, rates and inventory
   direction. Preserve uncertainty when the data cannot decide.
3. Test unique assignment fields as review candidates and quote
   qualified identifiers in portable exports. Repeat the evaluation
   with another independent schema before claiming generalization.
