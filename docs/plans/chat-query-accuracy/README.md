<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Chat accuracy after relationship approval

Help py-ontology users get accurate counts and totals when table and column
names are masked. Investigate the seven missed answers, fix the underlying
problems in a way that works across databases, and repeat the full benchmark.

The [investigation and benchmark results](results.md) cover the seven original
misses, what changed in each build and the cost of reviewing each proposal.

## In scope

- Trace the six wrong answers and one clarification. They involved counting
  line items, summing units sold and counting playlist entries or appearances.
- Implement fixes without relying on Chinook names, masked identifiers,
  question wording, known relationships or expected results.
- **Always use an LLM reviewer.** Give each generated SQL query a separate
  review, even when the automated checks find no ambiguity. This adds model
  calls, latency and token costs. A model verdict cannot grant permissions or
  override a blocked relationship.
- **Make the reviewer configurable.** By default, use a fresh call to the
  model that generated the SQL, with the same endpoint and thinking mode.
  Allow an administrator to select a separate reviewer. Benchmark each
  configuration with its own model and thinking mode.
- **Validate and self-correct.** Check proposed SQL against the question.
  When a check fails, give the model specific feedback and allow up to two
  corrected proposals. If the answer is still uncertain, ask the user for
  clarification and withhold the disputed result.
- Rerun the same 11 questions on each of the three approved instances with
  empty chat histories. Compare joins, ordered results and answers with the
  reference. Report improvements and regressions separately.

## Baseline

All three instances had the same 11 relationships approved through the UI.

| Configuration | Correct | Wrong | Asked for clarification |
| --- | ---: | ---: | ---: |
| Local Qwen | 7 | 4 | 0 |
| DeepSeek Flash with thinking enabled | 11 | 0 | 0 |
| DeepSeek Flash with thinking disabled | 8 | 2 | 1 |

## Design

### Reviewer settings

Add **SQL reviewer** to the packaged [model settings](../../../frontend/standalone/Models.tsx)
and [startup configuration](../../../py_ontology/config.py). Show which model
will review queries. Choosing “Use generating model” removes the override and
keeps review enabled. Existing installations need no new credentials.

For a separate reviewer, support the endpoint, model, API key and applicable
thinking mode. Use the existing [Test and Save flow](../../../py_ontology/web/models.py),
encrypted storage, masked readback and startup settings precedence. Explain
what the selected endpoint receives. Keep credentials tied to their endpoint.
Test that the reviewer can return a structured verdict. It needs no database
tools. Changing the reviewer alone should update chat workers without
interrupting ingestion, recompiling the source, rebuilding vectors or changing
approved relationships.

### What the reviewer checks

For a request to count items per group, first identify what one item represents.
Then check whether the query counts those items exactly once and groups them
as requested. A valid link to another table can still repeat each item.

| User asks for | What can go wrong | What to verify |
| --- | --- | --- |
| Items per group | The query counts groups or includes extra matches. | Follow the counted rows through each join and check for repeats or exclusions. |
| Units sold | A price or an identifier is summed. | Check the meaning of the source column against the requested unit. |
| Appearances by title | The query counts distinct catalog records. | Count membership rows and combine equal titles when requested. |

### How a query reaches the user

1. Keep the existing [SQL checks](../../../auto_ontology/retrieval/text_to_sql/react/run_sql.py).
   Refuse unsafe statements and enforce access rules before sending any
   query for review. Use the same rules for all attempted corrections.
2. Give the reviewer the question, SQL that would run, query purpose, permitted
   catalog descriptions, approved links and relevant column profiles.
   Exclude credentials, raw result sets, the generator’s explanation and
   benchmark answers. Treat descriptions and SQL comments as untrusted data.
   Judge exploratory queries as partial checks. Judge a final query against
   the full request, including filters, units, grouping, ordering and ties.
3. Ask the reviewer to accept the proposal, identify a specific error, or
   explain which evidence is missing. Check its claims against the catalog.
   Reject attempts to override access rules or use invented columns.
4. Send actionable feedback through the existing
   [submission loop](../../../auto_ontology/retrieval/text_to_sql/react/loop.py).
   Keep a single budget of two corrections per user question. Review each
   correction. A repeated query, cached result or final fallback must pass the
   same checks. If review is unavailable, report that failure and withhold
   the result. If the meaning remains unclear, ask one focused question.

The existing [join check](../../../auto_ontology/retrieval/text_to_sql/react/local_joins.py)
can use the saved approvals. The [check for repeated rows](../../../auto_ontology/retrieval/text_to_sql/react/fanout.py)
skips `COUNT(*)` and allows a repeated submission. The new checks should
recognize intentional repeats and flag unintended ones even on the last attempt.

## Verification

- Start from the seven saved failures. Trace which evidence reached the model,
  what SQL it produced, where validation allowed it through or stopped it, and
  whether the final response matched the returned rows. Distinguish recorded
  evidence from anything inferred by reproducing a failure.
- Test unrelated schemas with opaque names, repeated labels, unequal quantities
  and prices, and groups with multiple memberships. Include valid queries that
  count every membership and queries that should trigger clarification.
- Check that every eligible proposal received review. Test unavailable or
  malformed reviews, rejection on the last attempt, and the two-correction
  limit. Preserve permissions, relationship decisions and query limits.
- Verify that the default follows the generating model. Exercise a separate
  endpoint and reset it in the UI. Check persistence across restart and
  confirm that an unavailable reviewer cannot silently switch providers.
- Build the wheel with the compiled UI and matching UI source archive.
  Install it in a clean virtual environment before the benchmark.
- Use fresh copies of the preserved approved databases for each question.
  Check that the active links match and no automatic refresh or prior chat
  changes the comparison. Keep the reference answers outside the application.
- Run the installed package on all 33 prompts once each. Separate generator
  and reviewer calls. Report token usage where available, latency, corrections,
  exact answers, incorrect results and clarification requests by configuration.
  Replay the returned SQL independently. Count clarification as unanswered.
  The target is 33 correct answers, with all 26 previous passes preserved.
