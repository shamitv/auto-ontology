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
Review compares the requested units and grouping with the underlying
columns and warns about independent detail tables joined to a common parent.
The model gets up to two correction turns across the question. If the
problem remains, the application withholds the answer and asks for
clarification. A failed review blocks the result.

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
