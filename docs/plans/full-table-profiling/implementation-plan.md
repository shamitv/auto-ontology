<!--
SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
All rights reserved.
SPDX-License-Identifier: Apache-2.0
-->

# Implement full-table data profiling

*Proposed implementation · [Architecture](architecture.md) · [Design choices](design-choices.md)*

Give analysts exact counts of NULLs, blanks and repeated values, plus useful
statistics for numeric and other columns. Let ontology reviewers see the
evidence behind a proposed key, relationship or description. Start with
PostgreSQL and Chinook. Full scans require an explicit choice because counting
distinct values, grouping rows and calculating percentiles can be expensive.

Deliver the phases in order. Each phase builds on the preceding acceptance
tests. Phases 1–4 produce a working profiler that can run without a model.
Phase 5 adds optional semantic enrichment. Phases 6–7 expose the feature to
users and expand its operational coverage.

## Phase 1. Build the profiling worker and catalog

1. Add the [profile records](architecture.md#catalog-and-job-lifecycle) to
   the backend catalog with an additive Alembic migration. Record run status,
   selected tables, row coverage, snapshot time and metric version. Leave the
   existing sample and ontology fields intact.
2. Implement an independent job in the ingestion service. Start with an
   internal entry point that accepts catalog IDs and a mode, so integration
   tests can submit jobs before the UI exists. Do not schedule scans yet.
3. Resolve and validate the connection, schema, table and PII exclusions.
   Implement [read-only execution and limits](design-choices.md#coverage-and-cost)
   in the PostgreSQL adapter. Start with row counts. Persist each successful
   table atomically and record skipped, failed and cancelled work separately.

**Acceptance.** Migrate both an empty catalog and a populated one. Run a
full scan of all 11 Chinook tables as the read-only source role. Verify
3,503 tracks and 412 invoices. Repeat the scan with semantic compilation
disabled and with existing terms present. Both runs should complete without
changing terms, sample fields or source rows. A sampled track scan must label
its 1,000 rows as a sample.

## Phase 2. Measure completeness and cardinality

1. Generate grouped aggregate SQL for the [missing-value and distinct-count
   rules](design-choices.md#how-to-count-missing-and-repeated-values).
   Keep NULL, empty, whitespace-only and populated counts separate. Compute
   percentages from the stored counts.
2. Count repeated occurrences per column and duplicate complete rows per
   table. Return a reason when exclusions or unsupported types prevent a
   complete-row comparison. Never infer exact uniqueness from the existing
   95% sample heuristic.

**Acceptance.** Confirm the six-value example gives 50% missing and 80%
distinct among non-NULL values. Test empty tables, all-NULL columns, tabs,
line breaks, padded text and identical rows containing NULLs. Check that
one three-row duplicate group contributes two extra rows. Compare every
count against independent SQL over the same fixture.

## Phase 3. Add distributions and type-specific statistics

1. Implement the [per-type measures](design-choices.md#type-specific-statistics).
   Calculate the numeric aggregates and percentiles in SQL. Add histogram
   bins, text patterns, category frequencies and temporal coverage.
2. Preserve decimal totals and distinguish unavailable results from zero.
   Bound the size of stored distributions. Validate counts for every bin
   and keep category labels out of the profiling catalog.

**Acceptance.** Chinook invoice totals sum to **2,328.60**. For the values
`-2, 0, 2, 4, NULL`, expect four finite values, sum 4, mean and median 1,
population variance 5 and standard deviation √5. Compare floating-point
results within a relative or absolute tolerance of `1e-9`. Exercise constant
columns, non-finite numbers, mixed case, tied categories and dates across a
month boundary. Histogram counts must sum to the finite count.

## Phase 4. Detect patterns and anomalies

1. Implement [versioned rules](design-choices.md#from-observations-to-findings)
   for candidate keys, categorical fields and outliers. Store each finding's
   supporting profile, measured values, threshold and explanation.
2. Check declared and suggested relationships within the selected tables.
   Count orphan rows with a read-only anti-join. Respect connection scope,
   PII tags and the setting that disables foreign key probes.

**Acceptance.** Test a unique key, a key with one repeated value and a key
with one NULL. Only the first qualifies. For child keys `1, 1, 2, 3, NULL`
and parent keys `1, 2`, expect one orphan and 75% coverage. Use the integers
1 through 1,000 plus 1,000,000 as a numeric fixture. The full scan finds
one outlier. A test double that selects only the first 1,000 integers misses
it. This keeps the test independent of physical row order.

## Phase 5. Use profile evidence during semantic compilation

1. Read a compact, eligible summary before [key suggestion](../../../auto_ontology/semantic/fk_suggester.py)
   and [column description generation](../../../auto_ontology/semantic/deterministic.py).
   Apply the [freshness and privacy rules](design-choices.md#privacy-and-semantic-use).
   Label evidence with coverage and time. Keep the existing sample-based
   path available for tables without a usable profile.
2. Separate observations from proposed business meaning. For example, a
   negative amount can prompt a reviewer to check for refunds. Its sign
   alone cannot establish the refund policy. For existing terms, show new
   findings for review without resetting compilation or editing the glossary.

**Acceptance.** Capture model inputs with a deterministic test double. Verify
a qualifying profile contributes its missingness and distinct ratio. Repeat
with missing, stale, sampled, restricted and incompatible profiles. Each
must leave the prior compilation path usable. Extend the [PII canary
tests](../../../auto_ontology/semantic/tests/test_pii_canaries.py) to cover
profile writes, findings, prompts, responses and logs. Confirm certified
descriptions and manually edited terms survive a refresh unchanged.

## Phase 6. Expose the dashboard and authenticated APIs

1. Implement the [proposed operations](architecture.md#proposed-web-interface)
   in FastAPI and the Next.js gateway. Validate permissions and source scope
   for every read and action. Regenerate the [OpenAPI specifications](../../openapi/README.md#regenerating)
   in backend-first order.
2. Add **Data Profiling** to table details. Show last attempt, last successful
   snapshot, coverage, missingness, distributions and findings. Let readers
   inspect a column and compare compatible runs. Give administrators table
   selection, a full-scan cost warning, progress and cancellation controls.
   Let them enable profiling and model summaries independently in settings.

**Acceptance.** An administrator can start and cancel a run and inspect
per-table status. A viewer can read permitted results and receives HTTP 403
when attempting a scan or cancellation. Verify that an interrupted refresh
leaves the earlier result visible with its original timestamp. Test empty,
partial, failed and unsupported states, including keyboard access to the
underlying counts for each chart.

## Phase 7. Schedule, monitor and expand

1. Reuse the [ingestion scheduler](../../../auto_ontology/ingestion_service/scheduler.py)
   with an opt-in daily schedule per connection and explicitly selected
   table IDs. Let administrators configure coverage and enable or disable
   each schedule in settings. Wait for catalog ingest. Check the next due
   time on startup to avoid extra scans after a restart. Skip overlapping scans.
2. Compare compatible full scans for drift. Track elapsed time, tables
   completed, timeouts, cancellations, failures and profile age. Log IDs
   and safe error categories. Keep the latest successful profile per mode
   and prune older history after 30 days, subject to earlier privacy removal.
3. Add DuckDB and MySQL adapters behind the [connector capability checks](design-choices.md#portability).
   Run the same fixture suite against each engine before enabling it.
   Document supported metrics, cost limits and any differences in semantics.

**Acceptance.** Verify a restart does not duplicate work, a disabled
schedule starts no scans and cancellation releases resources. A missing
share change from 2% to 7% triggers a review finding. A schema change or a
sampled run prevents that comparison. Exercise a slow query, revoked access,
worker termination, a PII tag added after a scan and a large table under
concurrent chat traffic. Confirm limits hold and chat remains available.

## Release checks and rollback

Use a dedicated catalog and the [Chinook launcher](../../../dev_tools/chinook_poc.sh)
with the [local infrastructure instructions](../../infrastructure.md). Put
synthetic edge cases in a separate test database so the pinned seed remains
unchanged. Validate each result against the source with independent queries.
For example, the following read-only check uses the same three reference
values as the launcher.

```sql
SELECT
    (SELECT COUNT(*) FROM public.track) AS tracks,
    COUNT(*) AS invoices,
    SUM(total) AS invoice_sales
FROM public.invoice;
```

The expected row is **3,503 tracks, 412 invoices and 2,328.60 in sales**.

| Check | Expected result |
| --- | --- |
| Upgrade with profiling disabled | No additional source scans. Existing ingestion, sampling and question answering still work. |
| Compare the same table in both modes | Coverage and collection time are visible. A sampled result cannot replace a full result. |
| Change data during a multi-query scan | All metrics for one table reflect one snapshot. A subsequent run sees the change. |
| Remove a table from scope or tag a column as PII | No subsequent read, prompt or scheduled job exposes restricted metrics. |
| Fail one table in a multi-table run | Other tables complete. The run reports a partial result and identifies the failure. |
| Disable the feature after rollout | Schedules stop, outstanding work drains or cancels and the compiler resumes its existing behavior. |

Roll out first to the Chinook POC, then to selected PostgreSQL tables with
manual scans. Enable schedules only after measuring cost and latency on
representative tables. To roll back, disable profiling and summary consumption,
stop new dispatches and cancel outstanding work. Leave the additive catalog
tables in place for review. No semantic reset or source database change is
required.
