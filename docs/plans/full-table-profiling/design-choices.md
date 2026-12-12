<!--
SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Full-table profiling design choices

*Proposed design · [Architecture](architecture.md) · [Implementation plan](implementation-plan.md)*

## Coverage and cost

Start with PostgreSQL base tables and the [local Chinook deployment](../../infrastructure.md).
An administrator explicitly selects the tables to scan. Default the new
profiling feature, model summaries and scheduled refreshes to off. When
profiling is enabled, default new requests to sampled mode. A scan covers
the rows visible to the configured source role at the time of its snapshot.

| Mode | Population | Interpretation |
| --- | --- | --- |
| Sampled | One bounded selection of up to 1,000 rows, shared by all metrics for the table | Describes only the observed rows. A row prefix can miss rare values. |
| Full | Every visible row in a consistent table snapshot | Exact counts for that snapshot. A later write can change the answer. |

Both modes calculate aggregates in the source. In sampled mode, use one
materialized, bounded selection in the aggregate statement so every metric
sees the same rows. Skip checks that require an unbounded read. Never estimate
the table size from the sample or silently downgrade a timed-out full scan.

Use the [PostgreSQL connector](../../../auto_ontology/connectors/postgres.py)
and its identifier quoting and timeout support. Add a read-only, repeatable-read
transaction around all statements for one full table scan. Separate calls to
the existing `execute` method would otherwise acquire separate transactions.
Combine basic counts, then run costlier sorts, grouped counts and relationship
checks within the same snapshot. Limit the first release to one active table
per connection, 120 seconds per statement and 10 minutes per table. Cap each
statement at the remaining table budget. On expiry, roll back and report the
timeout. Release the source connection before publishing results.

## How to count missing and repeated values

Let **N** be the number of rows examined, **V** the number of non-NULL values
and **D** the number of distinct non-NULL values under the source's equality
rules. Store counts and compute percentages from them. Round only for display.

| Measure | Definition |
| --- | --- |
| NULL | `N - V`. A column's declared nullability is separate metadata. |
| Empty string | Non-NULL variable-length text with zero characters. |
| Whitespace only | Nonempty text matching PostgreSQL `^[[:space:]]+$`, including tabs and line breaks. |
| Blank | Empty strings plus whitespace-only strings. Excludes NULLs. |
| Populated | `V - blank_count` for text and `V` for other types. |
| Missing or populated percentage | Each category count divided by **N**, multiplied by 100. Total missing is NULL plus blank. |
| Distinct ratio | `D / V`. Count untrimmed text, including blanks. Show the percentage as `100 × D / V`. |
| Repeated occurrences | `V - D`, counting copies after the first occurrence of each value. |
| Duplicate rows | Sum of `group_size - 1` over groups of identical complete rows. Group matching NULLs together. Skip when any column is excluded or cannot be grouped. |

For example, the six values `NULL`, `''`, `'  '`, `'A'`, `'A'`, `'B'` contain
one NULL, one empty string, one whitespace-only string and three populated
values. The missing share is **50%**. There are four distinct non-NULL values
among five non-NULL observations, so the distinct ratio is **80%**. Conflating
NULLs and blanks before counting would hide the reason for missing data.

An empty table has zero counts and undefined percentages. An all-NULL column
in a nonempty table has 100% NULLs and an undefined distinct ratio. Represent
undefined results as unavailable with a reason. For fixed-width character
types, flag padding semantics and withhold the empty/whitespace split if the
source cannot preserve it.

## Type-specific statistics

| Type | Measures and interpretation |
| --- | --- |
| Numeric | Count finite values, negatives, zeros and non-finite values separately. Use finite values for min, max, sum, mean, population variance and population standard deviation. Preserve decimal precision for money. |
| Distribution | Use continuous percentiles at 5, 25, 50, 75 and 95 percent. P50 is the median. Show ten equal-width histogram bins, including the maximum in the final bin. Use one bin for a constant column. |
| Text | Measure min, mean and max character length over non-NULL text. Count leading and trailing whitespace, upper/lower/mixed case and shapes such as digits only or letters followed by digits. Use fixed patterns and retain counts only. |
| Category | For up to 25 distinct non-NULL values, compute frequencies using **V** as the denominator. Record ranked counts, the largest share and the number of categories below 1%. Keep raw labels out of the new profile. |
| Date and timestamp | Report earliest, latest, elapsed span, future count at scan time and gaps between distinct observed calendar days. Use UTC for zoned timestamps and preserve source-local dates for unzoned values. A gap alone does not imply missing records. |

Return unavailable statistics when there are no eligible observations.
Percentages of negative and zero values use the finite count. Text-pattern
and temporal percentages use **V**. A histogram bin's share uses the finite
count. Explicitly label unsupported operations for a type or connector.

## From observations to findings

| Evidence | Proposed finding and limits |
| --- | --- |
| Full scan, `N > 0`, `D = V = N` and no blanks | Candidate single-column key. Keep declared constraints authoritative. |
| Between 2 and 25 distinct values and `D / V ≤ 0.1` | Possible category. Show the counts so a reviewer can distinguish a status field from a small test population. |
| Value below `Q1 - 1.5 × IQR` or above `Q3 + 1.5 × IQR` | Count potential outliers using `IQR = Q3 - Q1`. With fewer than four finite observations or zero IQR, skip this rule and explain why. |
| Existing declared or suggested single-column relationship | In full mode, count non-NULL child rows with no matching parent using `NOT EXISTS`. Coverage is matched rows divided by non-NULL child rows. Skip when that denominator is zero. |
| Comparable full scans | Report row-count changes, percentage-point changes in missingness and changes in median and P95. Flag a missingness increase of at least five percentage points for review. |

Restrict relationship checks to selected, readable tables on the same
connection. Check both sides in the child scan's snapshot. Honor
[`PREVENT_SEMANTIC_FK_DB_QUERIES`](../../../auto_ontology/infra/feature_flags.py).
Compare runs only when source, table, column, schema fingerprint, coverage
and metric version agree. Keep individual findings explainable. A negative
invoice total, for example, warrants investigation before anyone calls it
a refund or a data error.

## Privacy and semantic use

- Resolve the connection and current [table filters](../../../auto_ontology/catalog/table_filter.py)
  before SQL generation. Deny takes precedence. Reject ambiguous or invalid
  scope. Recheck eligibility before publication and on every read.
- Apply [PII tags](../../../auto_ontology/dal/pii.py) to all computations,
  including grouped rows and join checks. If a column becomes restricted,
  immediately hide and purge its historical metrics and dependent findings,
  including whole-row duplicate counts. If tags cannot be read, withhold
  affected profiles. Tagging alone cannot identify every sensitive field.
- Keep row values, category labels, credentials and raw database errors out
  of profiling logs and model summaries. Restrict catalog reads to authorized
  users. Counts and extrema can still disclose information about small
  populations.
- Give the compiler only fresh, successful full profiles that pass the
  current scope checks. Use a 24-hour freshness window. Send coverage, age,
  missingness, distinct ratio and rule summaries for eligible columns.
  Withhold model summaries for populations below ten non-NULL observations.
  Keep numeric extrema, raw examples and histograms out of this new prompt.
- Preserve the existing [semantic workflow](../../architecture.md#generate-an-ontology)
  when there is no eligible summary. Never promote a suggested key to a
  constraint, overwrite certified content or treat past counts as live
  answers. Re-query the source for current business questions.

## Portability

Declare supported metrics, snapshot guarantees, read-only execution, query
limits and cost controls per [connector](../../../auto_ontology/connectors/registry.py).
Gate full scans on those capabilities and a passing reference fixture. Add
DuckDB and MySQL next. Keep other connectors on their existing behavior until
validated. Require a billing cap before enabling scans on metered warehouses.
Show unsupported metrics explicitly and label any future approximations separately.
