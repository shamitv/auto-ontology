<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Installed-wheel documentation comparison

**19 December 2026 · Qwen · Three fresh pairs with original identifiers**

[Use the dictionary](../py-ontology/local-api.md#review-a-sqlite-data-dictionary) · [All 225 comparisons](wheel-comparison.csv) · [Protocol and reproduction](benchmark.md) · [Earlier prototype](results.md)

**Median targeted score improved from 0/9 to 8/9.** Reviewed proposals
covered a median of 74 of 75 bindings, up from 66 descriptions. Every
pass supplied all nine previously missing descriptions. No run met the
9/9 release gate. Keep enrichment opt-in and require owner review.
The nine checks measure previously observed documentation errors. They
cannot estimate accuracy for arbitrary databases.

## What changed

| Run | Old wheel | New wheel before pass | Reviewed proposals | Withheld | Targeted checks, old → proposed |
| --- | --- | --- | --- | --- | --- |
| 1 | 66/75 | 66/75 | 74/75 | 1 | 0 → 8 of 9 |
| 2 | 66/75 | 66/75 | 72/75 | 3 | 0 → 8 of 9 |
| 3 | 66/75 | 66/75 | 75/75 | 0 | 0 → 7 of 9 |

The median gain was eight nonempty descriptions. The independently compiled
new wheel also scored 0/9 each time before the optional pass. Of 225 targets
across the three runs, 221 received reviewed proposals with locally resolvable
evidence references. The other four were explicitly withheld. Each run
also produced four separate rule candidates, excluded from these totals.

The first two columns in the CSV identify the run and table. A blank
column name identifies the table itself. Each row compares the old wheel,
the independently compiled new wheel before enrichment, and its reviewed
proposal. Only the nine predefined targets have scores. For the old and
pre-pass columns we used the semantic description when available, falling
back to physical prose. The review UI can also show a physical description
that differs from the semantic one.

All six automatic catalogs described **11 of 11 tables** and **55 of 64
fields**. The same nine reference fields lacked prose each time. All
six contained exactly the 11 directed relationships from the withheld
reference, with no extras, reversals, pending reviews or declared keys.
The extra pass leaves this graph intact.

### Targeted factual checks

| Target | Old wheel in all three runs | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- | --- |
| Track | Music only | Pass | Pass | Miss |
| Track.Bytes | Audio only | Pass | Pass | Pass |
| Album | Music only | Miss | Pass | Pass |
| Artist | Musician or band only | Pass | Pass | Miss |
| Genre | Music only | Pass | Miss | Pass |
| Customer.Country | Full spelling only | Pass | Pass | Pass |
| Customer.State | Abbreviations only | Pass | Pass | Pass |
| Employee.Address | Assumed workplace | Pass | Pass | Pass |
| Invoice.BillingCountry | Assumed full spelling or customer location | Pass | Pass | Pass |

All 23 passes corrected previous misses. The other four cases changed
wording but still failed. Run 3 broadened track types, yet implied that
each row had a composer credit. There are 977 missing credits among 3,503
tracks. Its artist definition restricted rows to artists credited on albums,
though 71 of 275 artists have no album. We scored both as misses under
the rule about unsupported additional assertions. The run 3 file-size
definition uses the field name for the unit and explicitly covers audio
and video. The country definitions need not list examples to pass.

The comparisons above concern administrator-visible proposals. We made no
owner decisions in the six runs. The candidate's ordinary native model
was unchanged after drafting in each case. A rejected, withheld or pending
proposal does not erase the previous catalog definition. Only an approved
or edited definition reaches the catalog and subsequent exports.

### Why the wording changed

- The old native samples covered two of five media-type IDs and five of
  25 genre names. The new scan saw all five formats and all 25 genres.
  Independent joins found 214 video tracks across 13 albums and seven
  artist IDs. The first proposed file-size definition explicitly covered
  audio and video. Its predecessor described audio storage only.
- The first run's reviewed proposal for `Employee.ReportsTo` explained the link back to another
  employee and the possibility of a missing manager. The prior field was
  blank. The playlist membership table now describes one track in one
  playlist. This is more useful than simply listing its two references.
- Of 59 customer regions, 29 are null and one recorded value is Dublin.
  Country values include 13 occurrences of USA for customers and 91 for
  billing addresses. All 412 billing countries currently match the linked
  customer countries. That coincidence cannot establish interchangeability.
- The first album proposal added a spoken-word category. Replaying the
  evidence from that catalog showed no such category. The two empty
  Audiobooks playlists contributed zero memberships and their names were
  absent from that packet. The reviewer allowed an unsupported inference.
  The same issue appears in the first genre reference field and the second
  table description for genres. The underlying error is still possible
  even when the correct category distribution is available.

### Evidence and rules

Replaying the installed collector on the first read-only copy reproduced
the stored summaries. All 11 tables fit in the scan budget, with 46 full
column profiles and 18 skipped. Full table
coverage does not imply every value was disclosed. Sensitive fields and
some small groups were suppressed. A citation connects a proposal to an
observation. It does not prove that every word follows from that observation.

| Question | Independent observation | Package result |
| --- | --- | --- |
| Can we infer the calculation of an invoice total? | Summing line prices or summing price times quantity matches all 412 invoices. All 2,240 quantities are one. Summing quantities matches none. | Ambiguous. Keep both matching alternatives and the counterevidence. |
| Is a line price equal to its linked catalog price? | All 2,240 linked rows agree. | Pairwise agreement for this snapshot only. |
| Is the catalog price the sum of line prices per item? | Only 1,728 of 1,984 purchased items match. There are 256 counterexamples and 1,519 items with no lines. | Contradicted. The row-level match does not validate a grouped calculation. |

The other two grouped hypotheses against file size and duration also
failed. These mechanically generated comparisons illustrate the noise
from testing unrelated numeric measures when units are unknown. None
became an executable metric, join or constraint.

### Other findings and gaps

- Run 1 withheld the catalog price, and run 2 withheld that price,
  composer and quantity. The validator required a direct relationship
  citation for the price and composer wording and rejected an ambiguous
  calculation for quantity. A conservative check can withhold useful prose.
- Run 2 assumed every customer had a company and phone. There are 49
  missing companies and one missing phone among 59 customers. Suppressed
  values do not establish completeness. In run 3, a claim of no fixed
  city list likewise went beyond the evidence.
- Run 1 narrowed an artist name to a performer or group. Runs 2 and 3
  implied that track records point straight to playlists. The actual path
  uses a membership table. The bridge itself was described correctly.
  A useful next check is consistency between a table, its fields and the
  verified paths before showing the combined dictionary.
- As a separate control the old wheel ingested a fresh copy with the
  original DDL. It preserved the 11 declared pairs and filled 63 of 75
  descriptions. It still described tracks and sizes as audio-only and
  employee addresses as workplaces. This arm used a different column
  order and was excluded from the paired scores.

## Readback and regression checks

1. The standalone Chromium check passed model setup, sign-in, source
   ingestion, catalog, glossary persistence, graph, chat and permissions.
   In a separate live test, the Documentation page displayed 75 bindings
   and four rules from a disposable copy of run 1. Selecting **Columns**
   distinguished the file-size field from a contradicted rule with the same
   label. The diff preview showed the physical original. The mapped semantic
   wording was different and was not separately previewed.
2. We approved only `Track.Bytes` on that copy through the UI. The worker
   rebuilt the index, leaving no stale active generation. A restart retained
   the decision. Only that physical and mapped definition changed. The native
   YAML and offline Cortex YAML each retained their own checksum across
   restart. All three parsed Ossie ZIP documents matched.
3. Native, Ossie and offline Snowflake conversion retained all 11 tables,
   64 bindings and 11 directed links, including the approved file-size text.
   The downloads had no sample arrays. Existing free text can still contain
   examples. The preflight identified missing object mappings for
   `InvoiceLine` and `PlaylistTrack`. The converter still emitted 64 facts,
   no dimensions, time dimensions or metrics, and dropped nonportable
   extensions. No Snowflake service or deployment was involved.
4. The repository Python suite passed 7,356 tests with three unconfigured
   live warehouse tests skipped. Four additional benchmark fixture tests
   passed separately. The frontend passed 85 tests.
5. On fresh copies of the frozen, unapproved first catalog, the eleven
   original-name chat questions produced 11 correct target joins, 11 correct
   replayed results and 11 exact answers. 11 passed all checks. Each copy
   began with an empty chat history. No question was resent. This checks
   existing chat behavior while proposals are pending.

## Setup, cost and limits

- The two local 1.4.0 builds were identified by content. The control came
  from `01cf2685` and the candidate from `ed9d2819`. The latter was installed
  in a new Python 3.12 environment after building from the same UI snapshot
  that ships inside the wheel. Later test, benchmark and documentation
  commits are separate from this measured build.
- Qwen4-35B-A3B-Uncensored-NVFP4 filled both chat model roles.
  The dictionary used the reasoning role for authoring and separate
  review calls. Embeddings used nemotron-3-embed-1b. Reranking was off.
  Structured generation used `dictionary-2`, up to eight slots per batch,
  a 5,500-token output limit, and one retry for disputed items.
  We enabled eligible example values for this **public** database only.
  The feature and example sharing both default to off. This comparison
  does not estimate performance with examples withheld.
- Each arm used a separate source file and empty instance directory,
  no imported model, prior conversation, approval or vector store.
  The [public fixture](../../../dev_tools/fixtures/sql/chinook.sql) supplied
  15,607 rows with names intact and a fixed [column order](wheel-layout.json).
  The fresh copies omitted types, constraints, indexes, defaults, keys,
  views and triggers. All six input hashes matched before and after.
  Masked data played no part in scoring.
- Controls ran first. Candidate runs overlapped on shared model servers
  instead of alternating with controls. Timings include contention, startup
  and indexing. Do not infer isolated model performance from the difference.
  This is a development benchmark on a known schema. It does not establish
  generalization to unseen databases.

| Run | Old total | New initial compilation and startup | Added pass to ready | New total | Scan | Draft + review calls | Input / output tokens | Reviewer changes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 79.61 s | 141.83 s | 699.84 s | 843.15 s | 83 ms | 18 + 18 | 58,991 / 72,143 | 29 |
| 2 | 79.51 s | 193.90 s | 871.39 s | 1,066.67 s | 120 ms | 20 + 20 | 67,070 / 95,594 | 37 |
| 3 | 83.81 s | 454.70 s | 639.12 s | 1,095.52 s | 119 ms | 18 + 18 | 58,101 / 76,266 | 31 |

The added stage took a median 11 minutes 40 seconds under load, ranging
from 10 minutes 39 seconds to 14 minutes 31 seconds. The controls took a
median 79.61 seconds end to end. The candidate took a median 1,066.67
seconds overall. Each run required 15 initial batches and three, five
or three additional draft and review pairs respectively. The 20-second
model probe sometimes failed under contention during auxiliary checks.
We retried failed startups on clean copies before submitting questions.

The reviewer counters include retries. The wheel saves the final proposal,
references and intervention reason. It does not retain every discarded draft
or full model prompt. Counts of actual revisions do not give an independent
accuracy score for the first author pass. We did not measure peak memory.

| Artifact | SHA-256 |
| --- | --- |
| Bare source | `c8e9cebc6e6df2ef85dc50fc71bd9cfa8f1ffed86ce18fd3445af96f2202e7bd` |
| Measured old wheel | `908394b7e284623951c609b9dacfc236f574b46bcfc043959d22c8c3149909a5` |
| Measured new wheel | `71307bf9ec7168b906795efb6f006a408b34a67b291dc28848cb2904787c313a` |
