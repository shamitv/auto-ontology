<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Customer glossary consistency and address descriptions in py-ontology

[Failure analysis](investigation.md) · [Build and test procedure](validation.md) · [Scoring rules](../benchmark.md) · [Previous results](../glossary-and-roles/results.md)

**Both target checks passed in all three final runs.** The fresh controls
also passed both checks. The [previous study](../glossary-and-roles/results.md)
had one failure in three for each. The fresh results show that the new
wheel produced consistent, useful definitions on these inputs. They
cannot establish how often Qwen will reject a sound description in the
future.

We compared the installed wheels at `fa68aa53` and `6fd36e32` with
Qwen4-35B-A3B-Uncensored-NVFP4. All 12 scored runs used independent
environments, catalogs and read-only SQLite copies with original names,
DDL and data. The six [intermediate runs](intermediate.csv) are excluded
from both arms. We kept the original checks and graded new wording
with build labels hidden. The [run ledger](runs.csv) covers the initial
catalog and the documentation proposed for owner review.

## What changed for the two definitions

| Check across three repetitions | Previous study’s last wheel | Fresh control | Final |
| --- | ---: | ---: | ---: |
| Customer table describes the support assignment | 3/3 | 3/3 | 3/3 |
| Customer glossary concept accepted | 2/3 | 3/3 | 3/3 |
| Customers.Region explains the geographic role | 2/3 | 3/3 | 3/3 |

**Chinook Customer.** Every final run produced “One customer with an
assigned support rep.” for both the table and the linked concept. The
reviewer received the role inferred from the referencing field, 59
matches in 59 rows, zero null references and a unique parent key.
Independent checks confirmed the concept was recorded on Customer and
linked through `SupportRepId` to `Employee.EmployeeId`. These checks are
additional to the six fixed Chinook glossary roles.

All three controls sent the same glossary request as the earlier
negative vote. All three received positive votes. In the final runs
the Customer evidence was identical across repetitions, while the
second entry in the two-item batch changed once. The [vote ledger](link-review.csv)
matches every model decision to the saved review status. A model
rejection still leaves the proposal unresolved. Owner approval remains
a separate step.

The [focused experiments](investigation.md) give stronger evidence
about the code changes. Qwen accepted three of four deliberately
swapped roles on its own. The package rejected all four. Repeating
the original correct request 12 times produced no rejection, so the
earlier vote's cause remains uncertain.

**Northwind Customers.Region.** The final wording was “Geographic
subdivision of the recorded address. Some rows in this snapshot have
no value here.” The first sentence explains the role supported by the
city, country and address fields without guessing a single format.
The second reflects 62 missing values in 93 records. Both affected
views preserved the source meaning in all three runs. We verified
the direct lineage and compared each view's missing count against SQL.
`Invoices.Region` had 1,329 missing values in 2,155 rows and
`Orders Qry.Region` had 520 in 830. See the [target checks](target-checks.csv).

The initial catalog overstated the abbreviation format in one control
and two final runs. The reviewed proposals corrected all three. The
package changes operate during documentation review. An owner who
uses the initial catalog without applying the proposed definitions
can still see these weaker descriptions. On the same evidence, the
final validator also rejects the previous reviewer rewrite “Region of
the customer.” and the earlier validator permits it.

## Scores by pair

Each cell shows control → final. The frozen definition list contains
nine primary and 14 additional checks per database. Coverage counts
all reviewed base tables and fields, including those outside this list.

| Check | Pair 1 | Pair 2 | Pair 3 |
| --- | ---: | ---: | ---: |
| Chinook initial catalog / 23 | 9 → 7 | 9 → 10 | 10 → 10 |
| Chinook reviewed definitions / 23 | 23 → 23 | 23 → 23 | 23 → 23 |
| Chinook coverage / 75 | 75 → 75 | 74 → 75 | 75 → 75 |
| Northwind initial catalog / 23 | 11 → 13 | 11 → 12 | 11 → 10 |
| Northwind reviewed definitions / 23 | 22 → 22 | 22 → 22 | 22 → 22 |
| Northwind coverage / 101 | 100 → 100 | 100 → 100 | 100 → 100 |
| Northwind view row meanings / 16 | 16 → 16 | 16 → 16 | 16 → 16 |
| Northwind view field meanings / 102 | 102 → 102 | 102 → 102 | 102 → 102 |
| Northwind view lineage / 102 | 102 → 102 | 102 → 102 | 102 → 102 |

Across the three repetitions, reviewed [definition scores](definitions.csv)
held at **69/69 for Chinook** and **66/69 for Northwind**. The only
remaining miss was `Products.UnitsOnOrder` in each Northwind run. The
source distinguishes it from stock on hand, but the business owner
must clarify whether the quantity covers incoming supply or outgoing
demand. This is why the Northwind runs have partial status.

`Invoice.BillingPostalCode` was unresolved in the second Chinook
control and reviewed in every final run. `Categories.Picture` was
unresolved once on the intermediate build only. Both fall outside
the fixed list. See [table coverage](tables.csv), [view results](views.csv)
and the four [supplemental descriptions](additional-roles.csv).
All four supplemental descriptions passed in every scored run.

## Glossary, owner workflow and exports

Each wheel passed all 18 required Chinook glossary roles and 24 paths
across repetitions, plus 24 Northwind roles and 30 paths. No false
paths or stale approvals appeared in the [concept checks](concepts.csv).
Both wheels recorded zero negative votes in 54 Chinook and 220
Northwind linked reviews apiece. The inventory question remained
unresolved before link review in each Northwind run.

All 12 owner workflows and [24 export checkpoints](exports.csv)
passed, including fresh-store reimports and offline Apache Ossie
conversion. Both wheels preserved all 11 declared Chinook relationships
and 13 declared Northwind relationships. Northwind had 10, nine and 10
inferred view links in successive runs on each wheel. The variable link
joined the company-name fields of Sales Totals by Amount and Quarterly
Orders. Export preserved each run's own set.

Offline Cortex conversion still maps all fields to facts, omits two
Northwind binary types and loses the glossary extensions. We did not
deploy to Snowflake or publish to PyPI.

Median documentation calls stayed at 45 for Chinook and changed from
95 to 94 for Northwind. Median tokens went from 82,895 to 83,322 for
Chinook and from 162,246 to 162,901 for Northwind. The shared model
service and three repetitions limit performance comparisons.
