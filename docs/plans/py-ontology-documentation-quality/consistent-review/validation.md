<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Reproducing the consistency comparison

[Failure analysis and focused checks](investigation.md) · [Scoring rules](../benchmark.md) · [Prior build](../glossary-and-roles/validation.md)

Both local builds identify as `py-ontology 1.4.0`. The package revision
and SHA-256 values distinguish the artifacts.

| Identity | Control | Revised |
| --- | --- | --- |
| Revision | `fa68aa53f9f5282815484844468226eeaf67d78d` | `6fd36e322897b61b8859f2685fd86e49299f4ac2` |
| Dictionary | `dictionary-18` | `dictionary-20` |
| Wheel | `081f397eecb44cbb08a7f82e0701f955a0e8e14bb23d7ad92068d13769efe0e0` | `523a78bc7c051001a10812b80b4c3b3dd45f0558a82f41f2cc884c07f01f0371` |
| Python source distribution | `ea0ff606b5c0b7227157ff44e3940babf73e86b8aa0ab18a48ee35b5c20a531e` | `b6f5076a27826dfed87509917d625432e740801f6e3cb533847315d18c8aa0f5` |

An intermediate build used `dictionary-19` at
`0a0cbc2b6db0f8bfc28e80b8f7cf2bb10a953812`.
Its wheel SHA-256 was `4c65d1b4617ed5b455ad5cb68747d75379d928eca70b24083392f86f31222840`.
The source package SHA-256 was `230d39fc8abb4a587fc52afceb452a5e989de9180138b9552bbc39cedc04f114`.
The [additional address checks](investigation.md#two-checks-on-a-different-schema)
motivated the final revision.

## Package checks

The [release tool](../../../../dev_tools/release_candidate.py) built the
revised distribution offline from a clean checkout. Verification included
rebuilding the wheel from the source package, checking 174 UI assets,
47 browser notices and the matching frontend source archive. The UI
archive SHA-256 is `df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.
The wheel added one documentation module and changed six others plus
the build manifest and wheel inventory.

In the clean checkout, `python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
passed **495 tests**. Starlette emitted one deprecation warning about
its test client. Ruff and format verification passed on all ten changed
Python files. A new virtual environment installed the wheel offline.
The dependency check, [package](../../../../dev_tools/check_wheel.py)
and [worker tests](../../../../dev_tools/check_workers.py) passed using
isolated Python outside the checkout. No package was uploaded.

## Fresh comparisons

1. Start with the [reference sources](../benchmark.md#freeze-the-inputs)
   and [endpoint configuration](../validation.md#reproduction-notes).
   Verify the model IDs Qwen4-35B-A3B-Uncensored-NVFP4 and
   nemotron-3-embed-1b. Use the former for authoring and independent
   review, temperature zero for dictionary calls, reasoning effort
   `none` and no reranker.
2. For each repetition install the pinned wheel into an empty environment.
   Run the [installed comparison harness](../../../../dev_tools/check_documentation.py)
   with isolated Python outside the checkout and the options
   `--document --include-examples --decisions "$DECISIONS" --observe`.
   Retain names, DDL and contents. Use examples only for these public
   fixtures, subject to the normal field restrictions. Allow automatic
   generation to start on connection. Keep previous results and the
   evaluation criteria out of the model requests.
3. Use a new instance, read-only source copy and output directory per
   run. Run both databases concurrently in this order for each source.
   Control 1, intermediate 1, intermediate 2, control 2, control 3,
   intermediate 3, then final 1, 2 and 3. Pair the three controls with
   the corresponding final runs by repetition. The six intermediate
   captures remain separate. This differs from the original sequential
   schedule. The final runs followed all controls, inference capacity
   was shared and the assignment replay overlapped the first control.
   Timing comparisons are descriptive only.
4. Check source digests after shutdown, hash the schema and typed row
   values, compare installed files against wheel contents and check
   run and database identities against one another and earlier trials.
   Score proposals before any owner action. For unique new wording,
   grade with build labels hidden. Reuse earlier ratings only for exact
   matches. Evaluate the four supplemental items separately.
5. A loopback observer captures vote and field decisions and hashes the
   model messages. Match each glossary vote to the saved concept and
   its status. Check the selected table and parent path, agreement with
   the table text, source projections and the address review outcome.
   Keep an unresolved concept separate from an unavailable review.
6. Exercise the [same owner decisions](../benchmark.md#linked-concepts-and-owner-review)
   and reimport exports in new stores with the same wheel. Check offline
   conversion with apache-ossie-snowflake 0.2.0.dev0 at revision
   `20af762ca6d1dc73a4691d020b24df2729cd12b7`. No live Snowflake
   deployment was attempted.
