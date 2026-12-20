<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Verification of the documentation fixes

The control is the previous study's **candidate**. Both builds support
automatic documentation, linked concepts and the revised exports. Compare
the wheel hashes because the local builds both carry version 1.4.0.

| Artifact | Control | Revised |
| --- | --- | --- |
| Git revision in UI manifest | `a9f5d309d202317cdac7061c7c182dd8ad5d83b4` | `9c2e674ba4fe09947661dcabe045b928edc0a1ae` |
| Wheel SHA-256 | `9b0b9aad15976fdaf2ca040aef31d587259533641b175509364d488316104d6c` | `9e8566fe24cce9ce5458c61dd572cfc717bd54bfd25540465ca647b1a37bdfea` |
| Python source distribution SHA-256 | `9a09cac96043528e21ba5fce4e234e20285d9c7f6a4ccbd7584ddaa4e33805a9` | `4100ef986f4ca2f11d1437fbcabf8ae5bacca4595c0da18ab92c8a58a457ada0` |
| Dictionary version | `dictionary-8` | `dictionary-12` |

The UI source SHA-256 stayed
`df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.
The release tool built the candidate offline in a clean checkout, verified
the source distribution, 174 compiled assets and 47 browser notices, and
checked the wheel rebuilt from source. The compiled assets matched the
previous build byte for byte.

## Verification outside the live comparison

- Ran `python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
  in the clean checkout. All 432 tests passed. The test client emitted one
  Starlette deprecation warning. Ruff checks and formatting passed on the
  affected Python code and tests.
- Ran the [wheel](../../../../dev_tools/check_wheel.py) and
  [worker](../../../../dev_tools/check_workers.py) checks in a separate
  Python 3.12 environment with only that environment's executables on
  PATH. These use disposable stores and local test servers.
- The comparison uses a local build. No publishing step or live Snowflake
  connection is involved.

## Comparison conditions

Follow the [original checks and owner actions](../benchmark.md) and
[reference fingerprints](../validation.md#reproduction-notes). For both
wheels use the [installed-package harness](../../../../dev_tools/check_documentation.py)
with `--document --include-examples --decisions "$DECISIONS" --observe`
and the original source database. Do not use schema removal or masking.
Every capture needs a new virtual environment, source copy, output
directory, application store and session. The evaluator compares actual
installed files with the wheel and checks the schema, keys, typed values,
database identity, initial approvals and source hash.

Use Qwen4-35B-A3B-Uncensored-NVFP4 for generation and review with
`reasoning_effort=none`, nemotron-3-embed-1b for embeddings and reranking
off. Both arms allow examples from the public fixtures. The package's
restricted-field rules still apply. A loopback observer sets the same
reasoning option in both arms and records model usage. No earlier
catalog, prompt answers or decisions are supplied to either arm.

This follow-up measures documentation quality. The two databases shared
the model services and their schedules overlapped. The first controls
ran before the fixes. Pair numbers identify repetitions. The controls ran
in repetition order and the candidates ran in the order 3, 1, 2 for each
database. Treat elapsed times as diagnostics because service load and
execution order varied. Three repetitions on these two sources cannot
establish a general accuracy rate.

The first Chinook candidate attempt failed its embedding probe during
another instance's reindex. It generated no dictionary. Two intermediate
builds, `ace91062` and `c76e5a27`, each generated a diagnostic capture
on each source. The former exposed overbroad classification suggestions.
The latter withheld a parent table because the pair of references repeated.
A third build, `41599ecc`, ran twice on each source and exposed the risk
of copying a line-level interpretation into a grouped summary. A fourth,
`1394c7d8`, ran twice on each source. Review found unsupported clock
precision in descriptions of date fields. After the
[additional fixes](investigation.md), all affected candidate runs started
again from new copies. The twelve intermediate captures remain separate
from the scored set. These public databases informed development, so the
comparison measures regression on familiar schemas. Generalization to
unseen databases remains untested.
