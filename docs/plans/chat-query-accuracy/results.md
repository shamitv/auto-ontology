<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Masked Chinook chat after relationship approval

19 December 2026 · py-ontology 1.4.0 · Linux · Python 3.12.16

## What failed

The [discovery study](../py-ontology/chinook-discovery-results.md) left the
masked links pending. An administrator then approved the 11 correct links
in each instance. Even with those links available, only 26 of 33 answers
passed. All six incorrect answers matched the rows the database returned.
Replaying their SQL independently reproduced every error. The seventh miss
was a request for clarification.

| Question | Configuration | Observed failure | Reference |
| --- | --- | --- | --- |
| 5 · Line items by billing country | Qwen | Counted invoices, giving USA 91 and Canada 56. | USA 494 and Canada 304 lines |
| 5 | Flash off | Joining a second set of detail rows through tracks multiplied the counts to 1,232 and 755. | Each line counted once |
| 6 · Units by title | Qwen | Summed customer IDs to get 215. | The Trooper, 5 units |
| 6 | Flash off | Summed unit prices under a quantity alias to get 4.95. | The Trooper, 5 units |
| 7 · Entries by playlist name | Qwen | Counted albums grouped by album title. | Music 6,580, 90’s Music 1,477, TV Shows 426 |
| 7 | Flash off | Asked which columns connect tracks and playlist entries. No final SQL was returned. | Count entries by the playlist name, including equal names |
| 8 · Appearances by title | Qwen | Counted 5 recordings called “2 Minutes To Midnight”. | 13 appearances of that title |

An approved relationship establishes which keys match. It cannot tell the
model which rows to count or which numeric field has the requested units.
The old checks allowed single-table queries and individually valid joins
that multiplied the measured rows. In the frozen catalog a customer key had
an inferred quantity label, while the actual quantity was described as a
flag. All 2,240 detail quantities were one. A value distribution alone
cannot certify a business meaning.

The original captures contain final SQL, rows, messages and event counts.
They omit intermediate proposals and model inputs. The catalog conflicts
are reproducible, but the records cannot establish exactly which label led
to a choice or which attempted join triggered the clarification.

## Changes and checks

The [catalog](../../../auto_ontology/retrieval/text_to_sql/react/review_catalog.py)
shows key direction, observed repetition and numeric profiles alongside
inferred descriptions. Small SQLite sources can supply up to three bounded
aggregate probes per question. A partial scan cannot establish constancy.
Metered connections skip these probes.

The [reviewer](../../../auto_ontology/retrieval/text_to_sql/react/sql_review.py)
gets a fresh call for each eligible query, including a final submission
that reuses a previous result. Static access and join checks run first.
Final review compares the requested units and grouping with the underlying
columns and warns about independent detail tables joined to a common parent.
Checks of samples and column distributions have their own review instructions.
The model gets up to two correction turns across the question. The second
turn is reserved for an answer. If the problem remains, the application
withholds the answer and asks for clarification. A failed review blocks
the result.

The [reviewer settings](../py-ontology/local-api.md#choose-an-sql-reviewer)
default to the generating model and thinking mode. The browser test used a
separate local model fixture. It checked invalid responses, saving, masked
readback after restart, removal of the override and startup precedence.
The live benchmark used the default on every configuration.

## Method

Each build ran the same 11 prompts on local `Qwen4-35B-A3B-Uncensored-NVFP4`
and twice on `deepseek-flash`, with thinking enabled and disabled. The
provider returned a rolling alias. All configurations used local
`nemotron-3-embed-1b` embeddings. Each prompt started with a fresh copy of
the same configuration’s approved snapshot, one successful compilation,
11 active reference pairs and zero conversations. Each prompt was sent
once per build. Results below report complete runs.

The [source fixture](../../../dev_tools/fixtures/sql/chinook.sql) retained
15,607 rows across 11 tables. The copy exposed to the package had shuffled
rows and columns, opaque names and no declared types, keys, constraints,
indexes, triggers or views. The application received only the question.
An independent scorer used the name mapping and reference answers, checked
the directed join and replayed returned SQL read-only. It compared ordered
rows and columns with the reference, rounding floating-point values to seven
decimal places, and checked the displayed answer against the rows.
Clarifications counted as unanswered.

## Why the builds differ

1. In `71ef5281` both Flash modes exhausted their attempts on diagnostic
   queries about units. Multiple diagnostics in one response could spend
   two attempts before the model saw any feedback.
2. In `7274ec2b` the generator received feedback from one batch together.
   This recovered all seven baseline misses. Flash with thinking enabled
   regressed on question 1. The reviewer rejected a check for missing
   references because it lacked the requested top-three result.
3. In `9aa1d59f` the reviewer received separate instructions for diagnostics
   and answers. The artist question passed. Flash off still rejected a
   profile of a constant column and suggested a price. Flash on returned
   the correct number by counting rows. That shortcut depends on the
   quantities in this fixture.
4. In `04488acd` a sample or an ungrouped set of column statistics gets a
   dedicated review. A probe can help rule out an unsuitable field. The
   final query still has to use the right field. A last correction must
   address the user’s question.
5. A separate check on in-memory copies doubled every quantity and
   recalculated the corresponding bill totals. The fourth build got every
   original question right, but two queries failed this check. Qwen counted
   rows for units. Flash off summed prices for spending. Build `a79cd947`
   added evidence about values that match a field on a referenced parent
   across every detail row. For ambiguous counts, the reviewer classifies
   the requested measure before assessing the proposed calculation.
6. Build `a79cd947` passed all nine arithmetic checks. Qwen asked for
   clarification on genre counts after several rejected tool calls. Its
   final query repeated a blocked proposal and never reached final review.
   The recorded digests cannot establish the exact error. A separate
   regression test reproduced a retry problem. The loop treated a blocked
   query as a completed call even after retrieval brought the missing
   table into view. The fix allows a fresh check and repeats exact visible
   identifiers when a name is invalid.

### Isolated reviewer checks

In a separate replay the reviewer initially accepted one wrong query
that summed prices inside a subquery, renamed them as units and summed
them again. Showing the input of each inner aggregate with its column
profile let the reviewer identify the mismatch. After that change the
reviewer rejected all six original wrong queries. The diagnostic review
accepted three previously rejected exploratory checks and rejected an
incomplete final answer. After adding the profile instructions, all six
replayed field inspections passed. One resubmitted as a final answer was
rejected. These calls used the corresponding generator settings and
disposable catalogs. They are separate from the chat scores.

### What the additional arithmetic check tests

The independent scorer copied both sources into memory and doubled all
2,240 quantities. It adjusted all 412 bill totals and verified that each
matched its recalculated line amounts. The scorer ran the saved SQL again
without model calls. Spending and units should double, and the number of
individual lines should stay the same. This tests the returned formulas
on changed inputs. It does not test fresh SQL generation on a new source.

On the fourth build, Flash off still reported 49.62 for the highest-spending
customer after the reference total rose to 99.24. Qwen still returned five
units after the reference rose to ten. On the fifth build, Flash off first
proposed the same simple price sum. The reviewer flagged the matching
parent field and the generator multiplied unit price by quantity. The
revised query returned 99.24, 95.24 and 93.24 on the changed data.

In the same run, Qwen received feedback on two exploratory queries
together. Its first final query used `COUNT(*)` for units sold. The
reviewer identified an additive quantity and rejected the row count.
The corrected query summed the quantity field. All three configurations
returned five units for The Trooper on the original data and ten on the
in-memory copy. They preserved the counts of 494 and 304 for the two
billing countries. All nine checks passed.

## Scope and limits

- The bounded profiles examine at most 20,000 rows per table. When the
  limit is exceeded the check withholds full-table claims. An equal value
  on a parent record suggests a possible rate. It does not establish a
  business definition. This comparison uses declared or manually approved
  references. Links inferred automatically lack the provenance needed for
  this extra check.
- The tests used one public dataset and a rolling model alias. Empty chat
  histories rule out reuse of earlier local answers. The data itself may
  be recognizable to a model. Model outputs can change between runs.
- Only the second check changed quantities, and every quantity changed
  by the same factor. The [synthetic SQL tests](../../../auto_ontology/retrieval/text_to_sql/tests/test_sql_review.py)
  also use unequal quantities and repeated display labels. The
  [profile tests](../../../auto_ontology/retrieval/text_to_sql/tests/test_review_catalog.py)
  cover hidden columns, duplicate keys, missing values and partial scans.
