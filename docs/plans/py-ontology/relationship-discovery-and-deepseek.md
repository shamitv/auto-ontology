<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Relationship discovery fixes and DeepSeek Flash validation

Make `py-ontology` discover reliable joins in SQLite databases without declared keys and answer questions from the rows its SQL returns. Compare local Qwen with DeepSeek Flash in both thinking and non-thinking modes on the same public Chinook data.

## In scope

- **Apply the new discovery process to newly configured sources only.** Leave previously compiled databases and their relationship decisions unchanged.
- Restore SQLite searches for unique parent columns and make lookup failures visible.
- Improve discovery when names are hidden. Use profile data and check for misleading matches, including the album join that lost 72 rows.
- **Save confident relationships and flag uncertain ones for review.** Show the competing parent columns and evidence for each. Keep pending candidates out of automatic joins.
- **Let administrators approve or reject candidates in the UI.** Preserve their decisions across restarts and later compilations.
- Ground chat answers in executed results. Check join direction, returned rows and written answers separately.
- Test both DeepSeek Flash modes and Qwen through the installed package. Repeat automatic discovery and chat on both Chinook variants with fresh application databases. Keep the API key out of logs, reports and Git.

## How discovery and chat should work

In the original named Chinook run, Qwen proposed all 11 foreign-key columns. The [resolver](../../../auto_ontology/semantic/semantic_fk.py#L834) requested a Boolean uniqueness filter that [SQLite search](../../../auto_ontology/vdb/search.py#L20) rejected. A temporary correction recovered all 11 links. On the masked input, a separate experiment that supplied more child columns saved seven wrong relationships.

**Discovery rules.** Apply the typed Boolean filter before ranking. Keep source and user restrictions intact. Report lookup failures separately from a successful search with no matches. Use permitted, fresh profile evidence to find candidates even when the LLM proposes none. Check actual parent uniqueness, directional coverage, lost rows and multiplied rows. A sampled uniqueness flag, a few matching integers or a nonempty join alone cannot establish a relationship. Keep uncertain candidates for review when checks are incomplete or several targets fit.

**Chat behavior.** Check the joins in generated SQL as well as stored links. Ask for clarification when an unresolved choice changes the answer. Use the executed rows to produce or verify prose. If results are incomplete or unavailable, explain the limitation and show only verified values. Test the employee self-join, the street-address shortcut and the album titles that previously disagreed with the returned rows.

## How review works

Five unique integer columns contain every artist ID found on an album. When the names are hidden, even a perfect value match can point to the wrong table. The review screen shows administrators the alternatives, how many rows match, whether each target is unique and why the package withheld the join.

| Administrator action | Result for the candidate |
| --- | --- |
| Leave pending | Keep it visible for review and out of automatic joins. |
| Approve | Make the selected relationship available for joins. |
| Reject | Keep it out of joins and remember the rejection when discovery runs again. |

**Review queue.** Put the review queue next to each source in Settings → Connections. Require administrator access for listing candidates and submitting decisions. Keep pending candidates separate because the [join selector](../../../auto_ontology/semantic/semantic_fk.py#L425) can re-enable a stored link. Rejecting a candidate should never approve a different one by default.

**Safeguard.** Check the evidence version when the administrator acts. If the source has changed enough to invalidate that evidence, show the updated comparison before applying a decision. Preserve the earlier decision in the history.

## Out of scope

No automatic rediscovery or administrator repair workflow for existing databases. An upgrade must not reset a semantic layer, rewrite existing links or start extra model calls to repair earlier results.

## Model comparison

DeepSeek's [December 14 release](https://api-docs.deepseek.com/news/news261214/) is V4.1-Flash-1214. The [official API](https://api-docs.deepseek.com/) uses the rolling alias `deepseek-flash`. Record the model served at test time, the mode, usage and cost. Both modes passed live structured-output and tool checks. See the [Chinook benchmark](chinook-discovery-results.md) for the measurements, failures and retests.

| Configuration | Fresh compilations | Independent questions |
| --- | ---: | ---: |
| Local Qwen baseline | 2 | 22 |
| DeepSeek Flash with thinking enabled | 2 | 22 |
| DeepSeek Flash with thinking disabled | 2 | 22 |
| **Total** | **6** | **66** |

**Provider integration.** The [package probe](../../../py_ontology/web/models.py#L86) expects strict JSON Schema output. Adapt the DeepSeek probe and runtime to use [supported JSON output](https://api-docs.deepseek.com/guides/json_mode/) with local schema validation. Set the [thinking mode](https://api-docs.deepseek.com/guides/thinking_mode/) explicitly for both language model roles in each run. Keep any provider metadata required between tool calls in memory only. Check a structured reply and a complete tool exchange for each mode. Record the outgoing mode and available response metadata. Flag unsupported calls or fallback instead of silently crediting another configuration.

**Comparison.** Hold the local embedding model, source copies and questions constant. Use only public Chinook data with the DeepSeek API. Each configuration receives one stripped database with original names and another with masked names. Keep the reference keys and name mapping outside the application. Freeze each compilation before any reviews and run each of the 11 questions on a separate copy with empty history.

Compare correct links, false links, candidates held for review, missed links, answer accuracy, response time, token usage and [API cost](https://api-docs.deepseek.com/quick_start/pricing/). Replay SQL read-only and check relationship direction, exact rows and prose separately. Report failures and retries. Treat the comparison as evidence from one fixture.

## Verification before delivery

- Test the SQLite search with true, false, missing and incorrectly typed flags. Confirm that scoped results stay isolated and that a failed lookup is visible.
- Require the named Chinook regression to recover all 11 expected relationships without extras, including after restart and export. For masked inputs, report unresolved cases separately and verify that known wrong joins are withheld.
- Exercise pending, approval and rejection through the packaged UI and FastAPI. Check permissions, stale decisions, restarts and recompilation. Confirm an existing database receives no repair job or relationship rewrite.
- Build the wheel and source distribution with the compiled UI and matching UI source archive. Install the wheel in a fresh virtual environment without containers. Run the comparison and deliver a report with sanitized evidence. Keep implementation commits small and signed off.
