<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Masked Chinook chat after relationship approval

19 December 2026 · py-ontology 1.4.0 · Linux · Python 3.12.16

**The last build passed 32 of 33 fixture checks, up from 26.** All seven
earlier misses now produced the reference rows. One of those answers used
a different country field with identical values. Flash with thinking off
asked for clarification on customer spending, a previous pass. The final
run retained 25 of 26 previous passes. No build passed every original
question and every additional arithmetic check in the same run.

| Build | Qwen | Flash on | Flash off | Total | Clarifications | Arithmetic | Median chat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Approved baseline | 7 | 11 | 8 | 26/33 | 1 | 5/9 | 7.77 s |
| `71ef5281` | 11 | 10 | 10 | 31/33 | 2 | 6/9 | 12.78 s |
| `7274ec2b` | 11 | 10 | 11 | 32/33 | 1 | 8/9 | 11.31 s |
| `9aa1d59f` | 11 | 11 | 10 | 32/33 | 1 | 6/9 | 11.27 s |
| `04488acd` | 11 | 11 | 11 | 33/33 | 0 | 7/9 | 10.28 s |
| `a79cd947` | 10 | 11 | 11 | 32/33 | 1 | 9/9 | 11.53 s |
| `01cf2685` | 11 | 11 | 10 | 32/33 | 1 | 8/9 | 11.53 s |

Each model column is out of 11 questions. The arithmetic column reports
separate replays of spending, line counts and units after changing quantities.
It includes no new chat requests. The median excludes server startup.

## Final review and usage

All 130 proposals in the final run reached the dispatcher. It rejected 15
attempts to access tables outside the retrieved catalog, five unknown table
names and four multi-statement submissions. The remaining 106 went to
review, including 73 exploratory and 33 final proposals. All 32 returned
queries matched accepted final reviews and replayed independently.
Ten of 11 requests for revision led to changed SQL. The last came at the
correction limit. No prompt was retried and no provider call failed.

| Configuration | Generator calls | Reviewer calls | Correction turns | Input tokens | Output tokens | Median chat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen | 73 | 35 | 3 | 527,158 | 34,137 | 11.53 s |
| Flash on | 44 | 38 | 3 | 319,458 | 34,790 | 13.28 s |
| Flash off | 59 | 33 | 4 | 386,537 | 6,585 | 6.02 s |

Tokens include chat generation and review. They exclude startup, embeddings
and isolated reviewer experiments. Model configurations ran concurrently
and shared the local services, so latency includes contention.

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
   table into view. Build `01cf2685` allows a fresh check and repeats exact
   visible identifiers when a name is invalid.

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
billing countries. All nine checks passed on that build.

### What changed on the last run

Qwen recovered the genre question. It used the correct join immediately
and returned Rock 1,297, Latin 579 and Metal 374. This query needed no
name correction, so its recovery cannot be attributed to the retry change.

On `01cf2685` Flash off asked for clarification on spending. The reviewer
rejected two exploratory queries with unweighted price sums. The final query
then ranked individual bills without grouping by buyer. Review correctly
flagged the missing aggregation. Its suggestion to add prices directly
was unreliable. The correction budget was spent and the application
withheld the result. The missing SQL earns no arithmetic credit.

The other eight queries passed the arithmetic replay. All three models
summed the actual quantity for question 6. For question 5, Flash off
grouped by the customer’s country instead of the requested billing country.
They agree on all 412 bills in this fixture, so the answer passes the
predefined comparison despite the wrong source field. Qwen also grouped
artists by name alone on question 1. The 275 artist names are unique here.
These findings limit what the scores establish about other datasets.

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
- Only the arithmetic replay changed quantities, and every quantity changed
  by the same factor. The [synthetic SQL tests](../../../auto_ontology/retrieval/text_to_sql/tests/test_sql_review.py)
  also use unequal quantities and repeated display labels. The
  [profile tests](../../../auto_ontology/retrieval/text_to_sql/tests/test_review_catalog.py)
  cover hidden columns, duplicate keys, missing values and partial scans.

## Package verification

The final benchmark used the locally built wheel from `01cf2685`, installed
in an empty Python 3.12 virtual environment. The build verified 168 UI
assets and the matching `frontend-1.4.0.tar.gz` archive. The wheel rebuilt
from the source distribution had identical contents. None of the 75
masked identifiers appeared in the wheel’s Python or JavaScript files.

The Python regression run covered local storage, semantics, vector search,
text-to-SQL and developer tools. It passed 2,111 tests and skipped 33
PostgreSQL integration tests because no server was available. Ruff,
the six standalone UI tests, the installed-wheel browser test and the
worker lifecycle check passed. Nothing was published.

The tested wheel’s SHA-256 is
`908394b7e284623951c609b9dacfc236f574b46bcfc043959d22c8c3149909a5`.
