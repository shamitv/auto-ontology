<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Recovering withheld definitions in py-ontology

**20 December 2026 · Qwen · Three fresh pairs of unmasked SQLite databases**

[All 225 comparisons](recovery-comparison.csv) · [Scoring rules](benchmark.md#comparing-two-dictionary-implementations) · [Previous study](correction-results.md) · [Using the dictionary](../py-ontology/local-api.md#review-a-sqlite-data-dictionary)

**The new wheel produced 225 reviewed definitions out of 225, with
no withheld or unresolved entries.** All three runs explained the byte
field as data size in bytes. All three also supplied usable descriptions
for the track and employee tables and the playlist identifier. Every
reviewed definition cited its own binding.

The fresh controls produced 223/225 reviewed definitions, compared with
221/225 in the earlier study. The controls already passed the size check
three times. Only one of the four earlier gaps recurred in the fresh
controls. The improvement in the new pairs is **two more reviewed table
definitions and one more primary check passed**. Both arms passed all 42
additional checks. The small sample does not establish a general error rate.

The table compares reviewed proposals from dictionary-5 → dictionary-6
before owner approval.

| Pair | Original checks (of 9) | Additional checks (of 14) | Reviewed definitions (of 75) |
| --- | --- | --- | --- |
| 1 | 9 → 9 | 14 → 14 | 75 → 75 |
| 2 | 8 → 9 | 14 → 14 | 73 → 75 |
| 3 | 9 → 9 | 14 → 14 | 75 → 75 |

The primary score rose from 26/27 to 27/27. The median stayed at 9
and the range changed from 8–9 to 9–9. All 26 previous primary passes
and all 42 additional passes held. Pair 2 recovered `Track`, the only
scored miss, and `MediaType`, outside both checklists. Two conflicting
acceptances caused the latter gap. The new run did not repeat that
problem. The other 52 entries per pair have no score in the CSV.

### What changed for readers

| Binding | New proposals across three runs |
| --- | --- |
| `Track` | The first described a catalog item assigned a genre and media type. All 3,503 rows have both. The other two used sale and playlist roles. Each included an observation allowing unsold tracks. |
| `Employee` | All three defined a staff member independently of customer contact or supervision duties. In run 3, the reviewer rewrote a checked retry to “One employee record, representing a staff member in this database.” The observation notes missing customer assignments. |
| `Playlist.PlaylistId` | Every run said “Identifier of this playlist record.” Each cited the local field and verified incoming link. The membership definition identifies both endpoints. |
| `Track.Bytes` | Runs 1 and 3 said “Size of the data for this track, in bytes.” Run 2 said “Size of the track's data, in bytes.” These cover both audio and video. |

We scored a size tied to the item in bytes as a clear description of
data size. We did not require the literal word “file” or an assumption
about the physical storage medium. The previous wording explicitly
left the measured quantity unknown. We counted control 1's “invoices and
playlists reference” as a business role. The path is ambiguous, so the
new check challenges that construction. As in the previous study, a
price for an individual track on the invoice line passes. Run 3 could
state “per unit” more clearly. Requiring explicit per-unit wording would
lower both arms to 41/42 on the additional checks. Every observed line
has quantity one, so price agreement alone cannot resolve that distinction.

**Limitations.** The artist lookup describes how records are used
without explaining who each credit represents. Some supervisor and
composer definitions repeat the missing-value observation. In run 3
`Employee.State` says “State name” for a province abbreviation. Some
address descriptions say “street” despite restricted profiles. The
eight employee addresses fit that description in the independent
reference. The reviewer cannot infer home or workplace from them.

Ordinary compilation alone still produced 66/75 descriptions and
scored 0/9 on the primary checks in every run. Nine reference fields
had no text. The CSV prefers a mapped semantic definition when available
and otherwise uses the physical description. Those versions differed
on 52–55 bindings per run. There were no competing semantic definitions
for one binding. The proposal columns use the actual review output
without filling gaps from the catalog.

## Why the previous run left gaps

The [previous study](correction-results.md#what-still-needs-review) found
four withheld proposals across three bindings, plus one reviewed definition
that lost the meaning of a measurement. The original database retained
rejection reasons, not the discarded sentences. The new controls and two
development trials captured the draft and proposed replacement separately
so we could distinguish a weak draft, a reviewer rewrite and a validation
error. These traces stayed private.

| Previous incident | What went wrong | Change in the wheel |
| --- | --- | --- |
| `Track`, pairs 1 and 2 | A list check and a subtype check blocked the two rewrites. The new traces reproduced rejection of neutral wording and of two documented ways of classifying a row. | Offer a row description based on up to two direct classifications with full coverage. Distinguish a cited pair of classifications from a list of possible values. |
| `Employee`, pair 2 | A claim about participation in a link failed. One employee has no recorded supervisor. Only three of eight employees appear as customer contacts. | An optional self-reference can support a local description without making any particular assignment compulsory. The phrase “whether or not” alone is no longer treated as an enumeration. |
| `Playlist.PlaylistId`, pair 3 | The validator blocked a direct-link claim on the target side of an association. | Offer an identifier role for a fully profiled, distinct target with no missing values and an observed incoming reference. A field that is also a child reference cannot get this shortcut. |
| `Track.Bytes`, pair 3 | The reviewer changed a size definition to a byte count and expressly left the quantity unknown. | For a supported inferred measurement, check the quantity and the explicit unit in both drafts and replacements. Keep data size separate from storage format, capacity and transfer rate. |

The [worker](../../../py_ontology/documentation/review.py) shares checked
[roles](../../../py_ontology/documentation/roles.py) and
[measurements](../../../py_ontology/documentation/quantities.py) with
the author and reviewer. If a dispute remains, one retry can use that
shorter proposal. Other fields in the same batch can still get a new
model draft. The next reviewer sees the previous objection and the
current evidence. The worker never treats a suggestion as approval.
An explicit refusal blocks the same normalized text on retry. A second
failure leaves a visible gap. If the request is too large, optional
suggestions go first.

The [profiler](../../../py_ontology/documentation/_snapshot.py) checks
numeric storage and sign without having to share raw examples. The size
inference requires compatible values and an explicit unit in the field
name. A bare byte count alone cannot establish that the data is a file.
The additional check does not apply to sampled or suppressed profiles,
declared primary keys or checked reference fields. Synthetic tests use
unrelated schemas for [classification and refusal](../../../dev_tools/tests/test_documentation_roles.py),
[units and counterexamples](../../../dev_tools/tests/test_documentation_quantities.py)
and [review decisions](../../../dev_tools/tests/test_documentation_review.py).
The runtime has no fixture-specific prompts, data, identifiers or answers.

### What the checks reproduced

In a separate offline check we collected evidence from the fresh control
copies using only the links discovered by the package. A checked retry
candidate was available for all five historical incidents with public
examples enabled. The old vague byte sentence failed the new validator.
With examples disabled, the self-reference, identifier and byte-size
suggestions remained available. The two classification suggestions did
not. The minimum support threshold suppresses rare groups in that mode.
This check exercised candidate selection without asking a model to
approve anything.

Two earlier development runs each returned 74 reviewed definitions.
The first (`db78b859`) withheld `Track` after rejecting a cited
classification and then a neutral qualifier. The second (`36d66698`)
withheld `Employee`. The phrase “may supervise other employees and be
assigned to customers” still triggered the population check. It can
reject a qualified statement as if it required a match. These trials
preceded the measured build and are excluded from both totals.

## What an owner will see

The dictionary is opt-in. With an enabled SQLite source, open
**Documentation → Refresh evidence → Refresh now**. Keep the example
setting appropriate for the source. Approve or edit individual proposals
before exporting. Installing a new wheel leaves saved text intact.
See the [administrator guide](../py-ontology/local-api.md#review-a-sqlite-data-dictionary).

We compared native YAML before and after drafting in each run. Pending
text never replaced catalog definitions. Each run preserved the eleven
expected directed relationships in native YAML, Apache Ossie and offline
Cortex conversion. This checks paths independently of prose. The
Ossie export still had no object mapping for `InvoiceLine` or `PlaylistTrack`.
The converter dropped nonportable extensions, classified 64 fields as
facts and produced no business metrics.
No live Snowflake deployment was tested.

We tested owner decisions in two additional browser sessions on the
measured wheel using a mock provider. We forced an unsupported record
requirement in one case and a vague byte count in the other. The worker
challenged each claim and independently reviewed a replacement. Approval
of the selected proposal survived a restart and changed only its
description in the native, Ossie and converted outputs. A viewer saw
the approved item without private evidence and could not export.
These mock sessions discovered nine links and preserved all nine.
They missed the employee self-reference and customer support link.
Their results are separate from Qwen's eleven-link scores.

## How to repeat the comparison

Use [both installed wheels](benchmark.md#comparing-two-dictionary-implementations)
with `--bare --layout … --document --include-examples`. We ran Python
3.12.16, separate 1.4.0 installations, Qwen4-35B-A3B-Uncensored-NVFP4
for generation and review, nemotron-3-embed-1b for embeddings and no
reranker. The dictionary requested a maximum of eight bindings and
5,500 output tokens per call. Per-run limits were 120 calls and 320,000
tokens. Example sharing applied only to the public fixture.

Every comparison started from a new unmasked source and a new application
store without prior imports, vectors, chat or decisions. A separate
reference supplied the expected rows, storage types and directed links to
the evaluator. The six SQLite copies had identical public data, all
15,607 rows and the [same layout](wheel-layout.json), without declared
types, keys, constraints, indexes, views, defaults or triggers.

We ran the controls first, then the development trials, then three
consecutive runs of the same measured candidate. Pair numbers identify
independent repeats. This order was not randomized. Timing and score
differences can reflect generation variability. We inspected all 75
definitions per run. The [rubric](benchmark.md#scoring-protocol) measures
known risks on one fixture. The two checklists are separate. A blank,
unsupported or vague proposal scores zero. A reviewed proposal is still
pending an owner decision. No subject-matter expert certified these
definitions.

| Input | SHA-256 |
| --- | --- |
| Bare SQLite source | `c8e9cebc6e6df2ef85dc50fc71bd9cfa8f1ffed86ce18fd3445af96f2202e7bd` |
| Control wheel, `2a50db4a`, dictionary-5 | `1ace450431d28004e7ff147005959b126749bd0cb27d19e7960cf9b3b0a072c1` |
| Measured wheel, `16b5c896`, dictionary-6 | `51ebe0459f5fae8e0849d00a3cc748b333eb29e1d50f955dca5b282b5b6d9aa5` |

### Time and model usage

Median time for the optional pass was nearly unchanged at 184.32 seconds
for the controls and 184.41 seconds for the revised package. The worker
retried 23 disputed entries across the three controls and 13 on the new
wheel. One of the latter used a checked local redraft. The remaining
retries went through the author. The reviewer made 63 accepted rewrites
in the controls and 67 on the candidate. These numbers include retries.
The scan took 77–159 milliseconds per run. The table reports calls and
tokens for the dictionary pass only.

| Build | Pair | Initial (s) | Pass to ready (s) | Total (s) | Drafts + reviews | Input / output tokens | Rewrites |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Previous | 1 | 78.84 | 181.46 | 261.18 | 18 + 18 | 62,400 / 47,858 | 23 |
| Previous | 2 | 79.59 | 184.32 | 264.81 | 20 + 20 | 69,912 / 47,500 | 15 |
| Previous | 3 | 82.63 | 196.63 | 280.16 | 18 + 18 | 63,175 / 49,523 | 25 |
| Final | 1 | 82.18 | 175.44 | 258.57 | 15 + 15 | 54,143 / 44,056 | 25 |
| Final | 2 | 78.46 | 184.41 | 263.75 | 19 + 19 | 67,367 / 44,982 | 21 |
| Final | 3 | 83.53 | 193.35 | 279.97 | 19 + 19 | 67,250 / 45,751 | 21 |
