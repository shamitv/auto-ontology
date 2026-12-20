<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Validating the postal correction in the installed package

[Investigation and replays](investigation.md) · [Study protocol](../benchmark.md) · [Control build](../recipient-role/validation.md)

## Artifact identity

Both builds report `py-ontology 1.4.0`. We saved the control artifacts
before editing the package and installed the pinned wheels for the
comparison.

| Artifact | Control | Revised |
| --- | --- | --- |
| Source revision | `7ae4ae459a476ed9b90db974ef9b0b46de3053a3` | `9a4bfe1eccda4fbb565c2a858301fe41455e3c86` |
| Dictionary revision | `dictionary-23` | `dictionary-24` |
| Wheel SHA-256 | `bb0b8ff49050b0a0dfc79b27371b53f595d7c68157f26652d1daaba3475d32e5` | `e6db9fc42a8c09277c6372e72f4ce62682571f130859a94b09c23dae1e606ff3` |
| Source distribution SHA-256 | `cca29609985f2e80d2418575d7f30872fbf0d875aa6ac96649349d2b1dd1d952` | `761f0072896d057fd29fca2422c7ed78beec8a9eff91987e823985e3a9f12439` |

The [release tool](../../../../dev_tools/release_candidate.py) built
the final artifacts offline in a clean checkout and verified the
rebuild from the source distribution. The wheels differ in three
documentation modules, the manifest and the wheel file inventory.
All 174 UI assets and 47 browser notices were verified. The unchanged
frontend source archive has SHA-256
`df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.

Ruff lint and format checks passed for the four changed Python files.
`python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
passed **594 tests** with one Starlette test-client deprecation warning.
In a separate clean environment, `uv pip check`, the
[wheel startup test](../../../../dev_tools/check_wheel.py) and the
[worker checks](../../../../dev_tools/check_workers.py) passed.

## Fresh comparison procedure

1. Use the [original fixture specification](../benchmark.md#freeze-the-inputs)
   and [environment](../validation.md#reproduction-notes). Retain all
   names, rows, keys, constraints, indexes, views and triggers. Use a
   separate read-only SQLite backup for each run.
2. Install a pinned wheel offline in a new Python 3.12 environment
   per run. Start a new store using isolated Python outside the checkout.
   Run the [comparison harness](../../../../dev_tools/check_documentation.py)
   with `--document --include-examples --decisions "$DECISIONS" --observe`.
   Keep the [owner decisions](../benchmark.md#linked-concepts-and-owner-review)
   and example consent constant. Restricted fields stay excluded from
   example collection.
3. Use Qwen4-35B-A3B-Uncensored-NVFP4 for author and reviewer,
   dictionary temperature zero, reasoning effort `none` and
   nemotron-3-embed-1b for embeddings. Leave reranking disabled.
   Run Chinook and Northwind concurrently in each repetition. Run all
   three controls, then three revised repetitions. Pair by repetition.
   The separate ten diagnostic votes shared model capacity during
   controls. Keep those votes out of the scored comparisons.
4. Check installed files, source schema and typed rows, post-run
   database digests and settings. Compare every run and catalog identity
   with the other scored runs and 125 earlier captures. Keep the
   snapshots, model messages and private IDs out of the report.
5. Score the initial catalog separately from pre-decision proposals.
   Retain nine primary and fourteen additional definitions, supplemental
   roles, coverage, view prose and lineage, glossary roles and paths.
   Keep prior ratings for matching texts. Grade new wording with build
   labels hidden.
6. Check both qualified postal fields separately. The billing field
   remains outside the frozen 23. The shipping field is already in the
   Northwind set. Verify the qualifier, postal meaning and absence of
   unsupported claims. Match the structured author response and
   reviewer decisions from a local observer to the saved definition.
   Confirm that evidence contains no postal values. Recompute related
   address comparisons on each public backup as a separate diagnostic.
7. Verify the owner workflow and native and Apache Ossie round trips
   before and after decisions. Use apache-ossie-snowflake 0.2.0.dev0
   at `20af762ca6d1dc73a4691d020b24df2729cd12b7` for offline conversion.
   The study includes no Snowflake deployment or PyPI upload.
