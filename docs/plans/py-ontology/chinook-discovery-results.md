<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Chinook relationship discovery and chat results

**19 December 2026** · py-ontology 1.4.0 · Linux · Python 3.12.16

**All three configurations recovered all 11 named relationships without extra links.**
Each answered all 11 named questions with the correct directed join, ordered rows and values. With names hidden, each held all 11 reference links for review among 64 possibilities and saved no automatic link. Before review, the package asked for clarification on every masked question. All 33 were left unanswered.

The earlier failure with intact names came from a SQLite retrieval defect. The resolver sent a Boolean uniqueness filter the SQLite implementation rejected. The earlier masked run also depended on the model proposing child columns. Inspecting values independently restored the candidates. Values alone still leave real ambiguity. Five different integer keys each match all 347 non-null artist references on albums exactly once. Only one describes the artist relationship.

## Results before administrator decisions

The [follow-up comparison](../chat-query-accuracy/results.md) covers the masked
instances after an administrator approved the 11 correct relationships.

Each row represents a fresh installation, one compilation and 11 independent questions. **Saved** and **Pending** count reference pairs. **Join** requires the intended relationship and direction. **Replay** counts returned SQL results reproduced independently. **Rows** compares ordered results with the reference. **Answer** checks the text against those results. A request for clarification earns no answer or join credit.

| Model | Schema | Saved | Pending | Join | Replay | Rows | Answer | Clarify |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen | Named | 11 | 0 | 11 | 11 | 11 | 11 | 0 |
| Qwen | Masked | 0 | 11 | 0 | 0 | 0 | 0 | 11 |
| Flash on | Named | 11 | 0 | 11 | 11 | 11 | 11 | 0 |
| Flash on | Masked | 0 | 11 | 0 | 0 | 0 | 0 | 11 |
| Flash off | Named | 11 | 0 | 11 | 11 | 11 | 11 | 0 |
| Flash off | Masked | 0 | 11 | 0 | 0 | 0 | 0 | 11 |

The new discovery rules apply to fresh SQLite sources. Existing compiled databases keep their relationships and receive no repair job.

The named cases counted direct reports by manager, joined invoices to customers by ID and paired album titles with their actual track counts. A review queue entry carries alternatives. Rejection leaves the other choices pending. A reviewed choice becomes available for joins only after approval.

## Method

- The [public Chinook 1.4.5 fixture](../../../dev_tools/fixtures/sql/chinook.sql) supplied the reference keys. Two copies kept the same 15,607 rows across 11 tables and 64 columns. Both used bare column names with no types, keys, constraints, indexes, triggers or views. Rows and columns were shuffled. The masked copy replaced table and column names with opaque identifiers. The application received neither the mapping nor the reference keys.
- Each source opened read-only in its own fresh instance. The six compilations used the installed wheel from `72c2b504`. The stored links matched each YAML export. Every question used an independent copy of the frozen instance, verified its export after restart and began with zero conversations. The original application databases and source files retained their hashes.
- The wheel from `d6bc23dd` ran all 66 final questions. Comparing wheel payloads showed that only four chat modules, the UI revision field and wheel file inventory changed after compilation. All discovery code and the compiled UI were identical. Only the question text went to chat. SQL was replayed independently with SQLite writes and database attachments disabled. The comparison retained row and column order and rounded floating-point results to seven decimal places.
- The browser check used a separate copy. In **Settings → Connections**, an administrator rejected the track key for the album artist column, then approved the artist key. Both actions returned HTTP 200. A server restart preserved the history and the export contained exactly the approved link. A separate SQLite integration test changed the source between review and approval, confirmed a 409 response, then checked the refreshed evidence, restart and recompilation.
- The [offline regression](../../../dev_tools/tests/test_chinook_relationships.py) rebuilds both variants from the repository SQL and exercises the value checks without a provider. Run `python -m pytest -q dev_tools/tests/test_chinook_relationships.py` in the development environment.

## Model comparison

Local chat used `Qwen4-35B-A3B-Uncensored-NVFP4`. All configurations used `nemotron-3-embed-1b` locally with reranking off. Both DeepSeek roles used `deepseek-flash` and sent the same explicit thinking mode. Both modes passed a JSON check and a tool exchange through the follow-up response. The API returned the rolling alias. The [December 14 release](https://api-docs.deepseek.com/news/news261214/) and [provider model table](https://api-docs.deepseek.com/quick_start/pricing/) identify the release behind it as V4.1-Flash-1214. The alias response alone cannot confirm a pinned revision.

Discovery seconds include startup and indexing. Median chat seconds measure from sending the question to the last response event, excluding service startup. Calls and tokens include language model probes during startup. Cached tokens form part of input, and reasoning tokens form part of output. Parallel runs shared the local endpoints, so the times reflect contention.

| Model | Schema | Discovery s | Chat median s | Calls | Input | Cached | Output | Reasoning | Est. API cost |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen | Named | 389.3 | 5.52 | 153 | 541,094 | 425,248 | 22,848 | 7,498 | Local |
| Qwen | Masked | 375.7 | 16.03 | 190 | 998,859 | 834,639 | 49,208 | 30,767 | Local |
| Flash on | Named | 388.9 | 5.02 | 120 | 199,354 | 141,055 | 15,135 | 5,097 | $0.0182 |
| Flash on | Masked | 386.6 | 10.77 | 130 | 355,968 | 274,935 | 37,506 | 24,771 | $0.0355 |
| Flash off | Named | 388.6 | 3.76 | 117 | 152,581 | 128,889 | 8,489 | 0 | $0.0090 |
| Flash off | Masked | 361.4 | 9.80 | 174 | 718,465 | 649,720 | 13,233 | 0 | $0.0202 |

The six compilations and final chat comparison used an estimated **$0.0830** in DeepSeek calls. Including the earlier discovery pilot and three development chat passes, metered DeepSeek usage totaled about **$0.3580**. Estimates use the [weekend rates](https://api-docs.deepseek.com/quick_start/pricing/) of $0.003 per million cached input tokens, $0.15 per million other input tokens and $0.60 per million output tokens. Local compute, separate adapter smoke checks and any account-specific billing adjustments are excluded.

## Failures and retests

- A discovery pilot recovered 9 of 11 named links. Two columns sharing the name `TrackId` looked unique in a sample. Full checks disproved both as parents. Excluding these from competition let the actual track key win in all three subsequent fresh compilations.
- The first set of 66 questions produced 33 correct named answers. On masked data, nine answers had the right values. Only four of those used the intended source relationship, including arithmetic and string lookups. The other five embedded names as literals. Seven more returned incorrect values, one claimed records were absent, and 16 requested clarification. Two interrupted service launches resumed before sending their questions.
- The second pass kept the 33 correct named answers and asked for clarification on 31 masked questions. One query summed file sizes as sales. Another used artist IDs as track counts. The next checks covered grouped measures and unresolved keys used as rankings. Replaying the earlier SQL against the final checks withheld all 16 masked queries from the first pass and both remaining masked queries from the second. All named queries remained eligible.
- The third pass returned 33 correct named results and 32 clarifications on masked data. One query equated playlist and invoice-line IDs, which both competed for the same child column. The final safeguard blocks that comparison in either direction. A separate replay verified the new wheel rejects it.
- One local embedding request timed out in the pilot. Three timed out during the named DeepSeek thinking compilation. The completed index contained all 64 columns, 55 attributes, 11 tables and 11 terms, matching the other named cases. One Qwen startup check timed out during the second chat pass and was retried before the prompt. The runner allowed one readiness retry before sending a question. It did not retry a question once sent.

## Limits

A masked database can still contain recognizable public content. A fresh instance rules out local history reuse but cannot rule out model training on Chinook. The safeguards cover the tested SQL patterns. More complex expressions and questions in other languages may need additional checks. They can ask for clarification on a valid grouped calculation whose identifiers do not match the question. A reviewer still needs domain knowledge. This single fixture does not establish that one model is generally better.

The tested code and UI were packaged locally, with 168 compiled UI assets and the matching UI source archive. The wheel rebuilt from the source distribution had identical contents. Rebuilding after the report changes only the UI revision and the wheel inventory. No package was published.
