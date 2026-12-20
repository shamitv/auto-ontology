<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Verifying inventory documentation in the installed package

[Investigation](investigation.md) · [Protocol](../benchmark.md) · [Control build](../consistent-review/validation.md)

## Build identity

Both installations identify themselves as `py-ontology 1.4.0`. Identify
the exact artifacts by SHA-256.

| Artifact | Control | Revised |
| --- | --- | --- |
| Source revision | `6fd36e322897b61b8859f2685fd86e49299f4ac2` | `add271a1ee1f3f77c6f2d6c8498a5a4cfc10a42b` |
| Dictionary version | `dictionary-20` | `dictionary-21` |
| Wheel | `523a78bc7c051001a10812b80b4c3b3dd45f0558a82f41f2cc884c07f01f0371` | `094fab5d1eff506965f73253d0ead2e993823e07208d3235272371bdc4c6e2ee` |
| Source distribution | `b6f5076a27826dfed87509917d625432e740801f6e3cb533847315d18c8aa0f5` | `6f7ba4ef82918d054f27f8986d1ba25d047ac72d99ee86453e26b5449115066d` |

The [release tool](../../../../dev_tools/release_candidate.py) built the
revised wheel and source distribution offline in a clean checkout. It
verified the rebuild from the source package, 174 UI assets and 47 browser
notices. The UI source archive SHA-256 remained
`df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.
The wheels differ in six documentation modules including the new
inventory module, the build manifest and the wheel inventory.

`python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
passed **530 tests** with one Starlette test-client deprecation warning.
Ruff and format checks passed for the seven changed Python files.
An isolated installation passed the dependency check,
[wheel test](../../../../dev_tools/check_wheel.py) and
[worker test](../../../../dev_tools/check_workers.py).

## Fresh runs

1. Follow the [fixture specification](../benchmark.md#freeze-the-inputs)
   and [environment notes](../validation.md#reproduction-notes). Use
   Qwen4-35B-A3B-Uncensored-NVFP4 for generation and review, with
   temperature zero for dictionary calls and reasoning effort `none`.
   Use nemotron-3-embed-1b for embeddings. Keep reranking off.
2. Install a pinned wheel offline in a new Python 3.12 environment for
   each run. Use isolated Python outside the repository with the
   [installed comparison harness](../../../../dev_tools/check_documentation.py),
   `--document --include-examples --decisions "$DECISIONS" --observe`.
   Use the [same owner actions](../benchmark.md#linked-concepts-and-owner-review)
   throughout. Public examples remain subject to field restrictions.
3. Keep original names, constraints, views, indexes, triggers and data.
   Start a fresh instance on a separate read-only copy per run. Check
   catalog and run identities against all other captures. Compare typed
   rows and schema with the reference, source digest after shutdown,
   settings and installed files against the pinned inputs.
4. Run the two sources concurrently within each repetition, first all
   three controls, then all three revised runs. Pair by repetition.
   This differs from the original alternating schedule. The separate
   reviewer probes shared capacity with controls. Compare usage and
   timings descriptively. No results, scores or previous catalogs are
   supplied to the model.
5. Grade before any owner action. Keep the original nine primary and
   fourteen additional definitions, required glossary roles and paths,
   and separate view checks. Hide the build label when grading new
   wording. Carry forward ratings for exact matches. Retain four
   supplemental checks and the earlier Customer and Region diagnostics.
6. For the inventory check, compare the saved proposal, concept and
   direct projection with the source. Check that positive balances
   coincide with shortages, count coverage and compare with observed
   customer-line totals. Record exact matches separately from missing
   groups. Match a local observer's direction and claim verdicts against
   the saved field status. Verify the draft, citations and aggregate
   evidence by hash and the glossary warning against the source note.
7. Reimport native and Ossie exports in fresh stores before and after
   the prescribed decisions. Use apache-ossie-snowflake 0.2.0.dev0 at
   `20af762ca6d1dc73a4691d020b24df2729cd12b7` for offline conversion.
   The study includes no Snowflake deployment or PyPI upload.
