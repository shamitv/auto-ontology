<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Release and comparison record

This record identifies the artifacts and test conditions for the
[paired comparison](benchmark.md). Both private builds report version
1.4.0. Use the SHA-256 digest to identify the tested wheel.

| Artifact | Control | Candidate |
| --- | --- | --- |
| Git revision recorded in the UI manifest | `63c373b39db5a6571eb7cc0702c34d72017493c0` | `a9f5d309d202317cdac7061c7c182dd8ad5d83b4` |
| Wheel | `439586f62946f3dff249f35ae2cddae31111aa443ba4334f8f8f78b042286f10` | `9b0b9aad15976fdaf2ca040aef31d587259533641b175509364d488316104d6c` |
| Python source distribution | `89b4dcd9cb96e3c5e7565aa1b6ec18999be532c319d57c5434a903da00b82559` | `9a09cac96043528e21ba5fce4e234e20285d9c7f6a4ccbd7584ddaa4e33805a9` |
| Bundled UI source archive | `2e8bd5cb042270331b0225334c35fa08d6bd709244ecb154273c9f8f6ef2c974` | `df84bbc395ccc37599c953dfb8d123f883ab83ca1809648a9dbfa33f0bc9780b` |
| Dictionary prompt revision | dictionary-6 | dictionary-8 |

## Release verification

- Built the candidate from a clean clone with `python -m dev_tools.release_candidate build --offline`.
  Node 24.23.0 and pnpm 10.34.3 were used at build time. The build
  checked two UI builds from the source archive, 174 compiled assets,
  47 browser notices, the source distribution and its rebuilt wheel.
- Installed in isolated virtual environments outside the Python import
  path of the checkout. Python 3.12.16, SQLite 3.55.0, uv 0.13.15,
  FastAPI 0.168.3, OpenAI SDK 2.54.0, SQLGlot and sqlglotc 30.41.0.
  Package checks ran with only the environment's executables on PATH.
  They required no Node server, containers or external catalog database.
- Ran `python -m pytest -q dev_tools/tests auto_ontology/dal/tests/local`
  in the clean checkout. All 360 passed. Starlette warned about future
  HTTP client compatibility in the test client. All 21 standalone frontend
  tests passed. TypeScript passed with stale generated Next validators
  excluded. The packaged UI uses the standalone build.
- Checked a real SQL query against a source while holding its documentation
  request at a loopback model fixture. Querying stayed available through
  cancellation. The [installed worker check](../../../dev_tools/check_workers.py)
  also covers interrupted compilation, reindexing and a second failing source.
- In Chromium, added a fresh SQLite database through the packaged UI,
  left examples off, waited for automatic drafting, approved a concept,
  inspected the export warning and downloaded the ZIP. Restarted the
  same instance and verified the same run ID and another download. This
  used synthetic data and a local test model, separate from scored runs.
- Opened a disposable control store at `local_009_provenance` with the
  candidate. Verified its application data at `local_010_concepts`.
  Restored the pre-upgrade backup to a separate directory and verified
  the data and integrity using the control wheel.
- Verified the [standalone API contract](../../openapi/py-ontology-api.json)
  and authorization, concurrent decisions, stale revisions, lost access,
  malformed imports, hidden dependencies, composite keys, quoted names,
  renamed measures and restricted evidence. A changed model after preflight
  returns 409. Deliberately damaged export structures return 422 with no
  attachment. Warnings for an unsupported mapping allow a structurally valid file.

## Excluded diagnostic runs

The first build, `a52695bb` (wheel SHA-256
`d62d60ef6765e26e56b511969e4cca6f30e88972eb840e55cc90228fda9235f2`),
passed tests with the repository's SQLGlot 30.17.0. On the first installed
Northwind run, the resolver selected 30.41.0. All 118 view entries were
unresolved. That version removed a qualification argument and changed the
scope interface for unions. The parser's safe fallback hid the exception
from users and returned missing evidence.

The [fix](../../../py_ontology/documentation/views.py) preserves a closed
schema and follows union branches on both versions. The SQL view suite
passed on each. The [installed-wheel check](../../../dev_tools/check_wheel.py)
now exercises a grouped view, a union and a hidden dependency. Unresolved
definitions also mark the run partial. The two initial Chinook captures
and that Northwind capture remain private diagnostic records. Restarted
the entire comparison on fresh stores. No diagnostic score enters the results.

## Reproduction notes

Use the [frozen decisions, source instructions and run order](benchmark.md).
The reference source hashes before SQLite backup were
`81e0c218a6446abf823b6681f3fbb711652eeb0e657546896932b3da3ec9d177`
for Chinook and
`1e60ec26cf8e9b16893c4306368a8cf462a4e15b0d03fb24ea549fd24c4ac86d`
for Northwind. The Northwind seed hash was
`5854b536dea3fe8c586223bf7b47a793727dd44c34fc32537a68a97fec8e2f4b`.
The harness compares schema definitions, keys and typed row values
including BLOBs, then verifies each read-only copy again after shutdown.
SQLite backup can change header bytes.

Use an unused virtual environment, a fresh output path and an absolute
path to the [harness](../../../dev_tools/check_documentation.py) for every
run. Run outside the checkout. Supply the endpoint and model pairs through
`REASONING_ENDPOINT`, `REASONING_MODEL`, `EMBED_ENDPOINT` and `EMBED_MODEL`.
The study used Qwen4-35B-A3B-Uncensored-NVFP4 as both chat endpoints
and nemotron-3-embed-1b for embeddings. Reranking was off. A private
loopback observer set `reasoning_effort=none` uniformly, forwarded the
original messages, and recorded request timings, schema and token counts.
The server did not expose a checkpoint digest. The endpoint may reuse
prefix computation across requests. No prior application state was shared.
This is a fresh comparison within that decoding mode. Earlier measurements
with different model settings are separate.

```bash
# Control
"$PYTHON" -I "$HARNESS" "$REFERENCE" "$OUTPUT" \
  --document --include-examples --decisions "$DECISIONS"
# Candidate in its own environment and output directory
"$PYTHON" -I "$HARNESS" "$REFERENCE" "$OUTPUT" \
  --document --include-examples --decisions "$DECISIONS" --observe
```

The decisions file is a JSON array with `table`, optional `column`,
`action` and an edit-only `text` per entry. Use the four rows from the
protocol in order. Only the evaluator reads that file, after saving the
pending catalog, dictionary and exports. No prompts contain reference
answers. Examples were enabled for these public fixtures only.

Readiness time measures service launch through the queryable signal.
The first successful catalog read followed that signal. The timed runs
did not send live chat requests. Compilation and indexing are included
in readiness time without separate timestamps. Draft duration uses the
server's start and finish timestamps. Completion time includes polling.
Total time includes preflight, decisions, reindexing and viewer readback.
Model counts cover successful chat completions including the setup probe
and exclude embeddings. Per-role token splits are available on the
candidate. Keep draft and review totals separate from model-call totals
when interpreting retries.

Offline conversion used Apache Ossie Snowflake 0.2.0.dev0 at
`20af762ca6d1dc73a4691d020b24df2729cd12b7` with the semantic YAML
taken directly from each ZIP. Reimports ran under the originating wheel
in separate SQLite stores. No package was published to PyPI, and no
model was deployed to a live Snowflake account.
