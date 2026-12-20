<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Validating delivery recipient definitions

[Investigation and controlled replays](investigation.md) · [Comparison protocol](../benchmark.md) · [Control build](../stock-direction/validation.md)

## Installed builds

Both builds have package version `py-ontology 1.4.0`. We saved the
previous artifacts before modifying the package. SHA-256 identifies the
exact files used in each arm.

| Artifact | Control | Revised |
| --- | --- | --- |
| Source revision | `add271a1ee1f3f77c6f2d6c8498a5a4cfc10a42b` | `1ff13df04a774d1fd9f9043caae5095b99cd3d4e` |
| Dictionary revision | `dictionary-21` | `dictionary-22` |
| Wheel | `094fab5d1eff506965f73253d0ead2e993823e07208d3235272371bdc4c6e2ee` | `4f3fa7410b1cbf23402de18fe9ee455c5ae9d7a6acb9f3d001a203d441ca1fd9` |
| Source distribution | `6f7ba4ef82918d054f27f8986d1ba25d047ac72d99ee86453e26b5449115066d` | `a0c66285222370043b77677763d04fa96b250485dfd34e2f5c47aef26affce73` |

We built and verified the revised artifacts offline in a clean checkout
using the [release tool](../../../../dev_tools/release_candidate.py).
The wheel comparison found changes in `documentation/addresses.py`,
`documentation/review.py`, the build manifest and the wheel's file
inventory. The 174 UI assets, 47 browser notices and UI source archive
were unchanged. The archive SHA-256 is
`df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.

Ruff formatting and lint checks passed for all three changed Python files.
`python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
passed **548 tests** with one Starlette test-client deprecation warning.
In a separate Python 3.12 environment the installed package passed
`uv pip check`, [wheel startup](../../../../dev_tools/check_wheel.py)
and [worker checks](../../../../dev_tools/check_workers.py).

## Reproduction

1. Use the [frozen sources](../benchmark.md#freeze-the-inputs) and
   [original environment](../validation.md#reproduction-notes). Keep the
   original table and column names, constraints, indexes, views, triggers
   and data. The study uses no masked or DDL-stripped variant.
2. For each run, install the pinned wheel offline into a fresh Python
   3.12 virtual environment. From outside the checkout use isolated
   Python and the [comparison harness](../../../../dev_tools/check_documentation.py)
   with `--document --include-examples --decisions "$DECISIONS" --observe`.
   Keep the [prescribed owner actions](../benchmark.md#linked-concepts-and-owner-review)
   identical. Use a fresh store and a separate read-only SQLite backup.
3. Use Qwen4-35B-A3B-Uncensored-NVFP4 for drafting and review,
   temperature zero and reasoning effort `none` for dictionary calls,
   nemotron-3-embed-1b for embeddings and no reranker. Public example
   consent does not lift field restrictions. Run both sources concurrently
   within each repetition. Run three controls first, followed by three
   revised repetitions. Pair by repetition number. Shared inference
   capacity, the six separate diagnostic votes during controls and
   running the builds in blocks limit timing comparisons.
4. Verify schema and typed rows, the post-run source digest and read-only
   mode, installed wheel members, run configuration and fresh identities.
   Compare the identities to each other and 111 earlier captures. Keep
   old ratings and the diagnostic replays separate from generation.
5. Score the initial catalog and pre-decision dictionary separately.
   Retain the nine primary and fourteen additional checks per fixture,
   view row meanings, field prose, lineage, glossary paths and supplemental
   roles. Reuse prior ratings for matching text. Grade new wording with
   build labels hidden. Preserve missing or unresolved proposals as misses.
6. For the recipient diagnostic, record the structured draft and reviewer
   decision at a loopback observer. Hash the author and review messages.
   Compare the final verdict, evidence and saved proposal before owner
   decisions. Trace each direct projection by its source column identity,
   then check the prose independently. Recompute the diagnostic joins
   on each backup. Keep raw requests, samples and private IDs out of the
   report. Continue the inventory, Customer and geographic checks.
7. Check native and Apache Ossie export and reimport before and after
   owner decisions, including offline Snowflake conversion with
   apache-ossie-snowflake 0.2.0.dev0 at
   `20af762ca6d1dc73a4691d020b24df2729cd12b7`. No deployment to
   Snowflake or upload to PyPI is part of the comparison.
