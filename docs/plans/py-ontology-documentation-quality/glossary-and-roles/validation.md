<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Verifying the installed packages

[Investigation](investigation.md) · [Benchmark](../benchmark.md) · [Prior build](../follow-up/validation.md)

Both wheels identify as `py-ontology 1.4.0`. Check the SHA-256 values to
distinguish them. Both were built locally. Neither was uploaded to PyPI.

| Identity | Control | Revised |
| --- | --- | --- |
| Packaged revision | `7a45676685c2ed97a1fba2300846e1035a2fdf37` | `fa68aa53f9f5282815484844468226eeaf67d78d` |
| Dictionary revision | `dictionary-14` | `dictionary-18` |
| Wheel | `58d05ee50e996e30ddd49720ae73a5c7a8f58c29a90516582e8eed2b773184b6` | `081f397eecb44cbb08a7f82e0701f955a0e8e14bb23d7ad92068d13769efe0e0` |
| Source distribution | `fccca493cac22c9a12338ae683b890fd111c2f8f81cbb70f15187e31dbb59ae9` | `ea0ff606b5c0b7227157ff44e3940babf73e86b8aa0ab18a48ee35b5c20a531e` |

## Build and test checks

- Built and verified the revised package offline from a clean checkout
  with the [release tool](../../../../dev_tools/release_candidate.py).
  The check included rebuilding from the Python source distribution,
  174 UI assets, 47 browser notices and the bundled frontend source.
  The frontend tarball SHA-256 is
  `df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b`.
  Comparing wheel members showed changes only to the four Python
  documentation modules, source manifest and wheel file inventory.
- Ruff checks and format verification passed for the six changed Python
  files. In a clean checkout, `python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
  passed **486 tests**. Starlette issued one deprecation warning about
  using httpx in its test client.
- Installed the wheel in an empty virtual environment, checked dependency
  compatibility and ran the installed [package](../../../../dev_tools/check_wheel.py)
  and [worker](../../../../dev_tools/check_workers.py) checks from outside
  the checkout. Both passed.

## Reproducing the comparison

1. Use the [pinned reference sources](../benchmark.md#freeze-the-inputs),
   [model settings](../validation.md#reproduction-notes) and the same
   [owner decisions](../benchmark.md#linked-concepts-and-owner-review) in
   each arm. Use Python 3.12.16 with SQLite 3.55.0. Run Qwen4-35B-A3B-Uncensored-NVFP4
   for drafting and review and nemotron-3-embed-1b for embeddings. Keep
   reranking off. For the dictionary calls use temperature zero and
   `reasoning_effort=none`.
2. Install each selected wheel into a fresh environment and invoke the
   [comparison harness](../../../../dev_tools/check_documentation.py)
   using isolated Python outside the source tree. Use a new instance and
   output directory and pass `--document --include-examples --decisions "$DECISIONS" --observe`.
   Leave the original names and DDL intact. Automatic generation starts
   on connection. Example sharing is enabled for these public fixtures.
   Field restrictions still apply.
3. Run the two fixtures concurrently, as in the most recent follow-up.
   The order for each source is control 1, [first build](intermediate.csv)
   runs 1 and 2, controls 2 and 3, [second build](second-build.csv)
   runs 3, 1 and 2, then final runs 1, 2 and 3. Pair numbers denote
   repetitions. Retain all three controls because the control wheel
   and inputs stayed fixed. Include all six final runs, including
   partial dictionaries. Keep the ten intermediate runs and the focused
   diagnostics separate. This differs from the original sequential
   protocol. Shared load and order limit timing comparisons.
4. Compare installed files to wheel members, verify source digests and
   compare schema SQL and typed row values with the references. Check
   that run and database identities are new and that there are no prior
   owner decisions. Keep review signals separate from ratings.
   The local observer records request hashes, usage and individual votes.
   Compare the votes to stored proposals before owner actions.
5. Score the [original lists](../benchmark.md) and the four supplemental
   items separately. Reuse ratings only for identical items and grade
   new wording with the build label hidden. The assessor is independent
   of Qwen. Reimport each export using the corresponding installed wheel.
   Use apache-ossie-snowflake 0.2.0.dev0 at
   `20af762ca6d1dc73a4691d020b24df2729cd12b7` for offline conversion.
   A structural pass does not establish semantic equivalence or a live
   Snowflake deployment.
