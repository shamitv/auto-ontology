<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen documentation corrections in py-ontology

**19 December 2026 · Three fresh unmasked comparisons · SQLite**

[All 225 comparisons](correction-comparison.csv) · [Reproduction](benchmark.md#comparing-two-dictionary-implementations) · [Using the feature](../py-ontology/local-api.md#review-a-sqlite-data-dictionary) · [First wheel study](wheel-results.md)

**The additional checks improved from 32/42 to 41/42. The original
checks fell from 25/27 to 24/27.** The revised dictionary distinguished
catalog prices from billed amounts, identified the membership bridge,
and consistently allowed credits without albums. Stricter review also
left gaps. Keep the feature opt-in and require an owner to check the
proposals. No final run met the full 9/9 gate.

We compared reviewed drafts from the previous package with reviewed
drafts from the new one. Each revision got three independent runs.
The table shows **previous → revision 3 → revision 4 → final**. Each
comparison used new source copies and empty application stores. The
previous wheel's control runs stayed fixed through both refinements.

| Pair | Original checks (of 9) | Additional checks (of 14) | Reviewed definitions (of 75) |
| --- | --- | --- | --- |
| 1 | 9 → 8 → 8 → 8 | 8 → 12 → 14 → 14 | 74 → 75 → 75 → 74 |
| 2 | 7 → 7 → 7 → 8 | 13 → 12 → 14 → 14 | 75 → 75 → 70 → 73 |
| 3 | 9 → 7 → 8 → 8 | 11 → 12 → 14 → 13 | 75 → 75 → 74 → 74 |

Median scores changed from 9 to 8 on the original checklist and from
11 to 14 on the additional one. Reviewed coverage fell from 224/225
to 221/225. Both builds supplied 191 of 192 column definitions, while
reviewed table descriptions fell from 33 to 30 of 33. Every reviewed
proposal had a resolvable citation for its own binding. A citation
alone does not prove a definition correct.

Ordinary compilation before the optional pass supplied 66 descriptions
per catalog and scored 0/9 on each run. All eleven tables had semantic
descriptions, and nine reference columns lacked prose. No physical
binding had multiple competing semantic definitions. Physical and
semantic prose differed on 51–55 bindings per run. The stronger fresh
control scored 25/27 after the optional pass, compared with 23/27
for the older study's three proposals. These comparisons use the
fresh control throughout.

## Which checks changed

On the primary checklist, 23 cases stayed correct, one improved,
two regressed and one failed in both builds. On the additional
checklist, 31 stayed correct, ten improved and one regressed.
This is a comparison of independent model outputs. A wording change
can also be due to generation variability.

| Build | Pair | Original misses | Additional misses |
| --- | --- | --- | --- |
| Previous | 1 | None | `Artist.Name`, `Customer.City`, `InvoiceLine.UnitPrice`, `Playlist`, `Track.GenreId`, `Track.UnitPrice` |
| Revision 3 | 1 | `Invoice.BillingCountry` | `Playlist`, `Track.UnitPrice` |
| Revision 4 | 1 | `Artist` | None |
| Final | 1 | `Track` | None |
| Previous | 2 | `Artist`, `Track` | `Track.GenreId` |
| Revision 3 | 2 | `Artist`, `Track` | `Playlist`, `Track.UnitPrice` |
| Revision 4 | 2 | `Artist`, `Invoice.BillingCountry` | None |
| Final | 2 | `Track` | None |
| Previous | 3 | None | `Artist.Name`, `Customer.Company`, `Playlist` |
| Revision 3 | 3 | `Album`, `Track` | `Customer.Company`, `Playlist` |
| Revision 4 | 3 | `Artist` | None |
| Final | 3 | `Track.Bytes` | `Playlist.PlaylistId` |

### What still needs review

| Final pair | Binding | What happened |
| --- | --- | --- |
| 1 | `Track` | The category-list check rejected the wording after retry. This lost a correct definition. |
| 2 | `Track` | The subtype check rejected a qualifier. The earlier proposal implied all tracks were purchased. Withholding still scores zero. |
| 2 | `Employee` | The link participation check withheld this table outside the two checklists. One employee has no recorded manager and only three serve as support representatives. |
| 3 | `Track.Bytes` | The reviewer replaced the size description with “Byte count recorded for this track” and said the quantity was unspecified. The final text fails the file-size check despite a reviewed status. |
| 3 | `Playlist.PlaylistId` | The direct-link guard rejected the definition after retry. The playlist and its membership table both passed. |

The four withheld definitions make all three final jobs partial. They
leave existing catalog text in place. In particular, a withheld table
proposal can leave an audio-only description in the automatic catalog.
The history records the final rejection reason without the discarded
text. We cannot tell which blocked sentences could have been safely
shortened. In pair 3 the reviewer recorded its reason for removing
“size”, so that loss is directly attributable to the review step.

Other text can still be repetitive. In two pairs the manager field
already acknowledged missing supervisors and the measured exception
repeated the point. “Street address” matches all eight independently
checked employee addresses. The model did not see those restricted
values and cannot establish the address purpose.

### Examples of improvements

- Every final run proposed “An entry in the Artist lookup that Album
  records can reference.” The next sentence identifies the missing
  incoming references. This describes the role without limiting the
  credit to a musician. It cannot explain a particular credit's identity.
- The first control withheld the catalog price. Its replacement said
  “Unit price recorded for the track itself, existing even without
  related invoice activity.” The paired claim is explicitly limited
  to observed linked rows.
- The third control suggested that track records point directly to a
  playlist. All three final descriptions named the membership bridge
  and allowed playlists without tracks. The data has four such playlists.
- The third control introduced an employer when describing a customer's
  company. The replacement identifies the recorded company. It does
  not establish employment. The source has 49 missing companies among
  59 customers.

### How to read the scores

- Each cell compares **previous → revision 3 → revision 4 → final**. The primary
  and additional checks measure different risks. We never pool them.
  A disputed, missing, vague or unresolved entry gets zero, even if
  its main noun sounds plausible. Each group has one score per binding
  per run. An approved link alone cannot pass a prose check.
- We require a meaningful row description. “A single track in the
  catalogue” plus a missing-link note alone does not explain its role.
  A recording or playlist item described without a format restriction
  can pass. A label can be concise if it identifies the field's role.
  The country must belong clearly to the invoice billing address.
  We counted the revision 3 phrase “the customer's billing address”
  without an invoice reference as ambiguous.
- A charge describes activity. The price on the catalog record must
  be distinguished from a billed line. We credited a per-track price
  on a line when it was clear what the line charged for. We withheld
  credit for explicit uncertainty about whether the price was per
  unit or for the entire line. We accepted “track listings” as a
  possible description of membership entries. We rejected claims of
  links straight from track records.
- These decisions matter in a small benchmark. In revision 4 run 1, the
  phrase “music catalog” describes the catalog instead of directly
  limiting the artist to a musician. We scored it conservatively.
  There are 214 video tracks across 13 albums and seven credits, some
  naming series. In run 2, “performer or group” directly excludes
  those credits.

The CSV has one row per binding per pair. The `before`, `intermediate`,
`second` and `after` prefixes correspond to dictionary revisions 2, 3,
4 and 5 respectively. It includes each wheel's
automatic definitions, proposed text, status, evidence IDs and reviewer
feedback. It also includes intermediate results. The outcome compares
the previous and final builds only. Empty scores on the other 52 bindings
mean they were outside the two checklists.

## Why the earlier proposals failed

The [first study](wheel-results.md) missed four of 27 primary checks.
We traced those misses through its stored batches and replayed the text
against the new checks. Each old miss now triggers a challenge. That
exercise locates the failure in the pipeline. The independent new runs measure
what Qwen actually writes when challenged.

| Failure in the earlier study | Evidence available at the time | Change in the package |
| --- | --- | --- |
| An album and a genre definition added a spoken-word category | The linked labels did not support it. The two empty Audiobooks playlists contributed no rows. | Ask for an inclusive role. Challenge invented lists and examples in both the draft and reviewer rewrite. Keep the observed labels in the evidence. |
| The artist definition required an album credit | The checked link counted 71 of 275 artists without albums. | Carry unmatched populations into each batch. Challenge descriptions that condition membership on an incomplete link. State the observed exception separately. |
| The track description implied a composer on every row | The batch already showed 977 missing composer values among 3,503 tracks. | Check field presence and keep optional or unobserved fields out of the record definition. Include the exception summary even when a wide table is split. |

The evidence was available for the original four misses. The author could
infer unsupported details, and its reviewer could accept them. Valid
evidence IDs alone did not establish the claims. Supplying more examples
would not have repaired those checks.

The [reviewer](../../../py_ontology/documentation/review.py) now checks
the author's wording and replacement wording against the same
[scope and binding rules](../../../py_ontology/documentation/grounding.py).
One disputed item can be redrafted and reviewed without repeating accepted
items. A contradictory acceptance, a correction with no change or an
unsupported rewrite can still lead to an explicit gap.

The old checks could also withhold a useful definition on the strength
of general words like “reference” or “sum”. Direct reference claims now
need the local child field and the cited parent. A path through a bridge
cannot certify a direct join. Calculations stay in the rule view. The
package can append a measured qualification to a reviewed definition,
with the supporting evidence IDs. Changing the data can remove it.

A separate set of [synthetic tests](../../../dev_tools/tests/test_documentation_grounding.py)
covers self-links, plural names, mixed storage, wide tables, reviewer
rewrites and changing data. The default collector now excludes withheld
numeric fields from comparisons. A fully populated snapshot cannot prove
that a field is mandatory. The runtime uses no fixture names, expected
relationships, row counts or model-specific corrections.

### What the two intermediate builds exposed

Shorter descriptions removed several unsupported claims, but some
rewrites lost useful detail. Revision 3 scored 8, 7 and 7
on the original nine checks. “A playlist” followed by an exception
about unreferenced records still failed to say what a playlist groups.
Two runs described the price on a track as a charge even when that
track had never appeared on an invoice. One reviewer replaced an
incorrect participation claim with a music-only definition.

Revision 4 addressed these failures in three ways.

- A complete, distinct pair of checked references on a bridge can
  identify the opposite endpoint. The summary uses the observed
  multiplicity and reports missing matches. The verifier skips this
  conclusion with ambiguous links, duplicate pairs, null keys or other
  visible columns. It uses the permitted schema projection.
- The author and reviewer are asked to explain the local role at each
  level. A measured comparison does not imply related activity for
  every parent. Checks challenge event wording on shared measures
  when child rows are missing.
- With several observed groups, checks challenge a narrowing adjective
  immediately before the name of the entity. These language checks
  use English phrasing and cannot catch every paraphrase. A qualifier
  attached to another noun can still slip through.

Revision 4 passed all 42 additional checks but failed the artist table
in every pair. It narrowed the catalog to music in pair 1, limited the
credit to a performer or group in pair 2 and withheld the definition in
pair 3. The table is a lookup. Its 275 rows include credits with no
albums, while others are associated with several genres. Neither fact
identifies what kind of person or entity each row represents.

Revision 5 uses a narrower factual definition for this situation. A
reference population must have a single checked incoming link, no
outgoing link, both matched and unused entries, and overlapping groups
observed through an indirect path ending at that same link. The package
derives a sentence from the two bindings. The author and separate
reviewer must use the supplied wording with its supporting link for an
inferred proposal. They can still decline to infer it. The rule cannot
create a relationship, publish text, or turn an unresolved definition
into an accepted one. It skips self-links and bridges. An independent
station and observation test removes the condition by referencing every
station, at which point the special wording no longer applies.

We retained both intermediate builds' proposals and scores. All three
final runs used the revised code without feeding earlier outputs or
the evaluation criteria into the model.

## Independent checks

The source contains 412 invoices. For every one, adding line prices
and adding price times quantity give the same result. Every one of
the 2,240 lines has quantity one. The evidence cannot identify the
intended formula. Line prices match the linked catalog prices for all
2,240 comparisons. Grouping by track gives a different result. Of
1,984 purchased tracks, 256 have summed charges different from the
catalog price. Another 1,519 tracks have no purchase at all.

The package recorded one ambiguous total and three contradicted
hypotheses in each run. The failed hypotheses include unrelated
comparisons to file size and duration. None creates a published metric.
The tests compare rows and groups separately and change values in
unrelated schemas to check that the qualifications disappear.

The twelve scored catalogs had the correct 11 directed links in native
YAML, Apache Ossie and offline Snowflake conversion. There were no
declared keys, pending links, extra pairs or reversals. Drafting left
the existing catalog unchanged. Sample arrays were absent from the
documentation downloads. Free text still needs checking before sharing.
Preflight warned about missing object mappings for `InvoiceLine` and
`PlaylistTrack`. Offline conversion still classified 64 fields as facts,
with zero metrics, and dropped nonportable extensions. These checks did
not exercise a live Snowflake service.

A separate disposable **mock-provider** browser test with examples off
approved the new pairwise qualification on the catalog price. Before
approval neither export contained the sentence. Only that binding
changed, and the physical and semantic descriptions, native download,
Ossie and offline Cortex output retained it across restart. There was
one decision and no stale active vector generation. A viewer could see
only the approved definition, without history or evidence, and could
not download the administrative export. The administrator could see
the checked bridge bindings. The 8,715 distinct pairs in the bridge
matched the data. The peer metadata was absent from all downloads.
The local mock discovered nine links and preserved all nine. This tests
approval and export independently of Qwen's prose.

Two additional loopback checks approved the indirect lookup wording
and verified that only that entry changed after restart and conversion.
With public examples enabled, a mock provider omitting token usage hit
the conservative fallback budget after 10 of 11 tables. The export
warned about the partial run. A separate mock reporting synthetic token
usage completed the pass. This budget behavior is separate from the
live Qwen results.

The full Python suite passed 7,419 tests. Three live connector tests
were skipped because Databricks, Fabric and MySQL were unconfigured.
The installed-wheel Chromium smoke test passed model setup, ingestion,
catalog, glossary persistence, chat, sign-in and viewer permissions.

## Time and model calls

The median time for the additional pass fell from 320.13 seconds
(range 314.08–341.06) to 196.58 seconds (160.18–214.50).
This includes the return to readiness. Initial ingestion is separate.
The final runs produced fewer output tokens and took more calls than
the controls. Elapsed time depends on server load.

Across the final runs the guards flagged 17 author drafts, blocked 11
reviewer replacements, retried 20 slots and added 30 evidence-based
qualifications. These counts include retries. A flag asks for a fresh look
at the wording. It cannot by itself establish a factual error.

| Build | Pair | Initial (s) | Pass to ready (s) | Total (s) | Drafts + reviews | Input / output tokens | Rewrites |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Previous | 1 | 80.81 | 320.13 | 401.82 | 16 + 16 | 52,316 / 79,272 | 30 |
| Previous | 2 | 81.35 | 314.08 | 396.53 | 18 + 18 | 58,312 / 77,316 | 36 |
| Previous | 3 | 81.47 | 341.06 | 423.39 | 16 + 16 | 51,846 / 72,072 | 32 |
| Revision 3 | 1 | 87.17 | 217.64 | 305.75 | 19 + 19 | 58,200 / 51,792 | 22 |
| Revision 3 | 2 | 80.47 | 178.28 | 259.55 | 18 + 18 | 55,989 / 41,748 | 22 |
| Revision 3 | 3 | 79.02 | 223.60 | 303.58 | 17 + 17 | 54,537 / 53,782 | 25 |
| Revision 4 | 1 | 337.08 | 208.46 | 546.44 | 18 + 18 | 60,403 / 49,688 | 27 |
| Revision 4 | 2 | 76.96 | 181.26 | 259.00 | 16 + 16 | 54,243 / 44,944 | 24 |
| Revision 4 | 3 | 81.23 | 187.32 | 269.35 | 18 + 18 | 60,535 / 45,839 | 29 |
| Final | 1 | 84.56 | 196.58 | 282.01 | 19 + 19 | 66,414 / 49,343 | 21 |
| Final | 2 | 80.12 | 214.50 | 295.45 | 19 + 19 | 67,086 / 53,802 | 26 |
| Final | 3 | 78.81 | 160.18 | 239.82 | 19 + 19 | 63,008 / 39,638 | 18 |

## Method and limits

- Each revision used an **installed 1.4.0 wheel in a separate Python 3.12
  virtual environment** and the [same harness](../../../dev_tools/check_documentation.py)
  with `--bare --layout … --document --include-examples`. Both the previous
  and the corrected packages drafted and reviewed definitions. The controls
  in the first study ran only ordinary compilation.
- Each run began with a new application directory, SQLite store, vectors,
  source copy and empty conversation and decision history. The public
  [fixture](../../../dev_tools/fixtures/sql/chinook.sql) supplied 15,607
  rows with unmasked names and the same [order](wheel-layout.json).
  Bare columns had no types, keys, indexes, defaults, constraints or
  other schema hints. We checked the twelve source hashes, values and SQLite
  storage classes against a separately loaded reference. No expected
  answers or reference DDL were supplied to the package.
- Qwen4-35B-A3B-Uncensored-NVFP4 filled both language model roles.
  Each draft and its review used separate reasoning calls, temperature
  zero, at most eight bindings and a 5,500-token output cap. Embeddings
  used nemotron-3-embed-1b. Reranking was off. Eligible examples were
  enabled only for this public benchmark. Neither dictionary generation
  nor example sharing is enabled by default.
- The control wheel came from `83838ca5` and used `dictionary-2`. The
  intermediate build came from `4877b241` and used `dictionary-3`.
  Revision 4 came from `c0936430`. **All three final runs** used
  `4540c3eb` and `dictionary-5`. We kept
  the three fresh control runs fixed. The first two controls ran before
  revision 3 and the third ran after it. The first run of revision 4
  overlapped with control 3 on the same model service. The runs were not
  randomized or balanced for timing. A separate pilot at `885d24f1`
  completed before extra synthetic tests exposed problems with small
  samples, plural names and conflicting verdicts. We retained this pilot
  privately and excluded it from the comparisons.
- The original nine checks are unchanged. The 14 additional checks come
  from problems in the first study. We wrote them down after starting
  the controls and before judging the new candidates. These are manual
  regression checks on a known dataset. Neither score estimates overall
  accuracy. We reviewed the remaining text for other issues without
  assigning it a score. The same model reviewed its own work in separate
  calls. There was no independent human subject-matter review.
- No owner approvals were made in the scored runs. The automatic text in
  the CSV uses mapped semantic prose first and physical descriptions as
  fallback. The proposal columns use the actual pending text, including
  blank entries. Scores refer to whole definitions. The notes flag
  borderline cases and errors. Model feedback is retained separately.
  Counts of changed definitions include reviewer changes on retries.

| Artifact | SHA-256 |
| --- | --- |
| Bare source | `c8e9cebc6e6df2ef85dc50fc71bd9cfa8f1ffed86ce18fd3445af96f2202e7bd` |
| Measured control wheel | `1c1942d787639eb1257e99d0c9bdbbc6b544843be38e3f2ae42259628a815560` |
| Revision 3 wheel | `f48ef0fb2aaec5242670decf9f7fc0575d01c8fada205edd442dbe685762a8bd` |
| Revision 4 wheel | `a83c07f715a56fb5007526414e8473dd8a10a5e14803eda8858e043ac4e037f5` |
| Final measured wheel | `0e5d896721c7bb37438d2bc35e2a070d7f7c80367b18abce9ddb11b8f1cbbc77` |
