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
| Git revision in UI manifest | `a9f5d309d202317cdac7061c7c182dd8ad5d83b4` | `c76e5a27cf4fc96f27ef2e51e0de89456ccee216` |
| Wheel SHA-256 | `9b0b9aad15976fdaf2ca040aef31d587259533641b175509364d488316104d6c` | `10f6967097ffad6a4e6112625ff4c3d0d96c2e944fe993f6005ebc7fa7fb752b` |
| Python source distribution SHA-256 | `9a09cac96043528e21ba5fce4e234e20285d9c7f6a4ccbd7584ddaa4e33805a9` | `0253aecac25e5664ee9f7febf297cf5c30cd55471d1b9d122a84462aecaa2cd9` |
| Dictionary version | `dictionary-8` | `dictionary-9` |

The UI source SHA-256 stayed
`df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.
The release tool built the candidate offline in a clean checkout, verified
the source distribution, 174 compiled assets and 47 browser notices, and
checked the wheel rebuilt from source. The compiled assets matched the
previous build byte for byte.

## Verification outside the live comparison

- Ran `python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
  in the clean checkout. All 408 tests passed. The test client emitted one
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
ran before the fixes. Rebuilding the candidate moved the first candidate
pair to the end. Pair numbers identify repetitions. Treat the recorded
elapsed times as diagnostics because service load and execution order
varied. Three repetitions on these two sources cannot establish a
general accuracy rate.

The first Chinook candidate attempt failed its embedding probe during
another instance's reindex. It generated no dictionary. Both completed
diagnostic runs of the intermediate build `ace91062` were also excluded
after the additional safeguards described in the
[investigation](investigation.md). Replacement runs start from new copies.
The earlier captures remain separate from the scored set.
