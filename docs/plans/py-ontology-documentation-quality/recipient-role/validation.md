<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Validating delivery recipient definitions

[Investigation and controlled replays](investigation.md) · [Comparison protocol](../benchmark.md) · [Control build](../stock-direction/validation.md)

## Installed builds

All builds have package version `py-ontology 1.4.0`. We saved the
previous artifacts before modifying the package. SHA-256 identifies the
exact files used in each arm.

| Build | Source revision | Wheel SHA-256 | Source distribution SHA-256 |
| --- | --- | --- | --- |
| Control, `dictionary-21` | `add271a1ee1f3f77c6f2d6c8498a5a4cfc10a42b` | `094fab5d1eff506965f73253d0ead2e993823e07208d3235272371bdc4c6e2ee` | `6f7ba4ef82918d054f27f8986d1ba25d047ac72d99ee86453e26b5449115066d` |
| Intermediate, `dictionary-22` | `1ff13df04a774d1fd9f9043caae5095b99cd3d4e` | `4f3fa7410b1cbf23402de18fe9ee455c5ae9d7a6acb9f3d001a203d441ca1fd9` | `a0c66285222370043b77677763d04fa96b250485dfd34e2f5c47aef26affce73` |
| Final, `dictionary-23` | `7ae4ae459a476ed9b90db974ef9b0b46de3053a3` | `bb0b8ff49050b0a0dfc79b27371b53f595d7c68157f26652d1daaba3475d32e5` | `cca29609985f2e80d2418575d7f30872fbf0d875aa6ac96649349d2b1dd1d952` |

We built and verified the revised artifacts offline in a clean checkout
using the [release tool](../../../../dev_tools/release_candidate.py).
The wheel comparison found changes in `documentation/addresses.py`,
`documentation/review.py`, `documentation/roles.py`, the build manifest and the wheel's file
inventory. The 174 UI assets, 47 browser notices and UI source archive
were unchanged. The archive SHA-256 is
`df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.

Ruff formatting and lint checks passed for all four changed Python files.
`python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
passed **550 tests** with one Starlette test-client deprecation warning.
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
   within each repetition. We ran three controls, one
   [intermediate pair](investigation.md#the-adjacent-address-failure-in-the-intermediate-wheel)
   and three final repetitions. The scored comparison pairs each control
   with the final build by repetition number. Shared inference capacity,
   separate diagnostic votes during both arms and running the builds in
   blocks limit timing comparisons.
4. Verify schema and typed rows, the post-run source digest and read-only
   mode, installed wheel members, run configuration and fresh identities.
   Compare the identities to each other, the two intermediate runs and
   111 earlier captures. Keep old ratings and the diagnostic replays
   separate from generation.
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
