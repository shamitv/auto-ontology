<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Verification of the follow-up build

[Scope and failure analysis](investigation.md) · [Comparison protocol](../benchmark.md)

Both local packages report version 1.4.0. Identify a build with the
following SHA-256 values or the revision recorded in the UI manifest.

| Artifact | Control | Revised |
| --- | --- | --- |
| Git revision | `9c2e674ba4fe09947661dcabe045b928edc0a1ae` | `7a45676685c2ed97a1fba2300846e1035a2fdf37` |
| Wheel | `9e8566fe24cce9ce5458c61dd572cfc717bd54bfd25540465ca647b1a37bdfea` | `58d05ee50e996e30ddd49720ae73a5c7a8f58c29a90516582e8eed2b773184b6` |
| Python source distribution | `4100ef986f4ca2f11d1437fbcabf8ae5bacca4595c0da18ab92c8a58a457ada0` | `fccca493cac22c9a12338ae683b890fd111c2f8f81cbb70f15187e31dbb59ae9` |

## Software checks

- Built from a clean checkout using the offline
  [release tool](../../../../dev_tools/release_candidate.py). It checked
  the wheel rebuilt from the Python source distribution, the 174 compiled
  assets, 47 browser notices and the bundled frontend source archive.
  The source archive hash was
  `df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.
  The two wheels differ only in six Python documentation modules, the
  build manifest and the wheel file inventory.
- Verified the installed [wheel](../../../../dev_tools/check_wheel.py)
  and [workers](../../../../dev_tools/check_workers.py) in a fresh virtual
  environment. These checks use disposable stores and local test servers.
- Ruff checks and format verification passed for the changed Python files.
  In the clean checkout, `python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
  passed 464 tests with one Starlette test-client deprecation warning.
- The package was built locally. There was no PyPI upload, live Snowflake
  deployment or migration of an existing installation.

## Reproducing the comparison

Use the same [reference inputs and environment variables](../validation.md#reproduction-notes)
and [scripted owner actions](../benchmark.md#linked-concepts-and-owner-review)
in both arms. Run the [installed-package harness](../../../../dev_tools/check_documentation.py)
from outside the checkout, in isolated mode. The flags for **both** wheels
are `--document --include-examples --decisions "$DECISIONS" --observe`.
The documentation pass starts automatically. The examples option applies
to these public sources and does not lift the package's restrictions on
sensitive fields. Leave masking and schema stripping off.

Use Qwen4-35B-A3B-Uncensored-NVFP4 for drafting and independent review
calls and nemotron-3-embed-1b for embeddings. Disable reranking. A local
loopback observer sets `reasoning_effort=none` and records request times
and token usage. The evaluator reads the saved output. Neither the rubric
nor prior text or approvals are part of the generation requests.

The two databases run concurrently. The scored order for both is
control 1, control 2, revised 2, revised 1, control 3, revised 3.
Each virtual environment starts empty. Verify installed package members
against the selected wheel, check read-only source hashes and compare the
ordered schema and typed row values to the reference. Check distinct run
and database identities against both prior studies and the intermediate
captures. Repeat the export checks at pending and approved stages. Use the
original wheel for fresh reimports and apache-ossie-snowflake 0.2.0.dev0
at `20af762ca6d1dc73a4691d020b24df2729cd12b7` for offline conversion.

## Intermediate builds and order changes

After the first two controls, one diagnostic run per database used
`7421928b`. Synthetic counterexamples uncovered two incomplete checks.
A projected child could still hide an otherwise eligible lookup, and the
measure detector could miss a quantity modifier before the state word.
The parser and the explanation now use a shared rule. Full SQLite profile
tests cover both word orders. The revised lookup test inserts a competing
view and a competing base relationship separately.

Those two diagnostic captures were set aside before scoring any revised
text. Then `c63e1d21` (wheel SHA-256
`a6e00beac1f42f156daa75269ea07e66e48164ef272fd43430587e7abbba2b40`)
ran twice per database. Its second repetition exposed a vague child
price and a technical endpoint description. Both are covered by the
[additional checks](investigation.md#additional-findings-during-the-comparison).
The [intermediate results](intermediate.csv) retain the four scores
from that build separately.

The changes arrived while the second control was running. We kept
all fresh controls because the control wheel and inputs were unchanged.
Every revised run used a new environment, source and store with the
final wheel. All finished runs from the two listed builds count, including
partial dictionaries and failed quality checks. Pair numbers denote
repetitions. Shared load and the order change limit timing comparisons.
