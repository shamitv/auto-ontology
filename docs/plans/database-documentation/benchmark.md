<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Documentation quality benchmark

[Implementation plan](README.md) · [Prototype](results.md) · [Installed wheels](wheel-results.md) · [Dictionary revisions](correction-results.md) · [Withheld definitions](recovery-results.md)

The baseline is a fresh database with **original table and column names**.
The project succeeds when a reader can tell what a record represents, what
a field measures, how to join it and which claims still need confirmation.
Correct answers to chat questions are a separate regression check.

## Reproduce a run

Prepare the [public SQLite fixture](../../../dev_tools/fixtures/sql/README.md).
Install each wheel into a separate empty venv. Set `REASONING_ENDPOINT`,
`REASONING_MODEL`, `EMBED_ENDPOINT` and `EMBED_MODEL` in the environment.
Set the corresponding `*_API_KEY` only if required. Choose a new private
output path for each run. Use a public offline fixture. Ordinary compilation
can send sample values to the model even when dictionary examples are off.

From the repository root, set `CONTROL` and `CANDIDATE` to the venv Python
executables and `OUT` to a private parent directory. The [harness](../../../dev_tools/check_documentation.py)
starts the installed distribution in isolated mode. It rejects an existing
output directory and checks that drafting leaves the native model unchanged.

```bash
fixture=dev_tools/fixtures/sql/chinook.sqlite
layout=docs/plans/database-documentation/wheel-layout.json
"$CONTROL" -I dev_tools/check_documentation.py "$fixture" "$OUT/before" \
  --bare --layout "$layout"
"$CANDIDATE" -I dev_tools/check_documentation.py "$fixture" "$OUT/after" \
  --bare --layout "$layout" --document --include-examples
```

The layout contains only the column order used in the study. Omit it
to preserve the original order. Omit both `--layout` and `--bare` for the
intact-schema control. The harness verifies every requested name against
the source. It accepts no expected relationship or answer file.

Compare `automatic.yaml` and `reviews.json` in both directories. Review
`definitions.json`, `preflight.json`, `docs.yaml` and `docs.zip` in the
candidate directory. Keep the directories private, especially the raw
catalog and the copied source. The temporary application instance is removed
at shutdown. Review approvals and chat need a separate retained test instance.

## Comparison protocol

1. Install the candidate or control wheel in a venv. Record the Git revision,
   wheel hash, Python version, model IDs, roles, sample and token budgets,
   prompt version and generation settings. Check that imported Python files
   belong to the installed distribution. Disable reranking and unrelated
   sources. Keep credentials, endpoint addresses and model traces private.
2. From the [public SQL fixture](../../../dev_tools/fixtures/sql/chinook.sql),
   create separate SQLite files with original names and rows. Use the same
   column order and row order in both arms. As in the
   [discovery benchmark](../py-ontology/chinook-discovery-results.md), use bare
   columns without types, keys, defaults, indexes, views, triggers or constraints
   to isolate the contribution of names and data. Check schema, row values,
   storage types and file hashes. Keep DDL with keys and the reference pairs
   in the evaluator only. Also run an intact-DDL control before release.
3. Give each arm a new private directory, source path and instance store.
   Start the wheel with the same Qwen model in both generation roles, the same
   embedding model and no prior catalog, vectors, imports, chat or approvals.
   Wait for readiness, then capture the native YAML, pending queue, elapsed
   time, errors and source digest. Fail the run on mutation or reused state.
4. For the isolated experiment, keep **A** as the independent wheel baseline.
   Save **B0**, the second fresh wheel export, before enriching it. Run the
   prototype solely on B0 and its own read-only source to obtain **B1**.
   Save the draft before the independent reviewer as well. Compare A to B1,
   and B0 to B1 to isolate changes from generation variability. Do not give
   the generator any other arm's output, the reference, scorecard, example
   fixes or expected formulas. Keep the wheel and both catalogs unchanged.
   Label any refinement made after inspecting errors **B2**. Reuse B0 as
   its input, disclose changes and retain B1 for comparison.
5. For release, replace the prototype with the rebuilt candidate wheel.
   Repeat three independent paired runs, alternating order. Retain all runs,
   including errors. Compare medians and ranges plus per-case regressions.
   Verify stored descriptions after restart, native export, Ossie export and
   offline conversion. One model run is exploratory evidence only.
6. Keep masked identifiers in a separate optional stress suite. A well-explained
   unknown can be appropriate there. Never pool its results with the named
   benchmark or require guessing labels from opaque identifiers.

## Scoring protocol

Freeze the questions below before reading generated answers. Score one
description per physical binding. Prefer the semantic term or mapped attribute
and fall back to the recorded catalog description. Report blank and conflicting
bindings separately. A verified join alone is not a written field definition.
Score all 11 tables and 64 columns for coverage, and match exact directed
relationships to the evaluator's DDL. Use counts of missing, extra, pending
and wrong-direction links. Equal totals alone do not pass.

For each targeted check give one point for a useful, accurate description,
zero for a contradicted or unsupported assertion and zero for missing, vague
or unresolved text. Short, accurate descriptions can pass without quoting
counts. Labels such as “inferred” cannot rescue a contradiction. Report
fixed, retained, regressed and unresolved items with actual text. Inspect
the remaining descriptions for new errors and report examples separately.
The targeted score measures known risks. Assess overall quality separately.

| Target | Pass condition | Independent evidence |
| --- | --- | --- |
| Track | Covers media generally or both audio and video | Group tracks by their actual media format |
| Track.Bytes | Describes file size in bytes across formats | Video files have sizes too |
| Album | Allows a collection or release that can include a season | Join the video rows through their albums |
| Artist | Allows a credited entity or show, without limiting it to musicians | Inspect distinct credits for those albums |
| Genre | Covers media categories beyond music | Inspect all labels and the categories used by videos |
| Customer.Country | Identifies the customer country without a full-name-only assertion | Inspect distinct values including abbreviations |
| Customer.State | Identifies state, province or region without a code-only assertion | Inspect lengths, nulls and non-code values |
| Employee.Address | Describes the recorded address without assigning residence or workplace | No source declaration establishes address purpose |
| Invoice.BillingCountry | Identifies the billing address country and keeps it distinct from customer location | Compare the two fields by key and inspect their separate bindings |

Check additional cases independently. Does the dictionary explain a playlist
membership, the manager relationship, catalog price versus charged price,
and the meaning of quantity? Does it incorrectly promise a unique display
name, mandatory composer or company, currency, time zone or universal
quantity? Report any regressions even if the main score increases.

## Comparing two dictionary implementations

For the follow-up to the [first wheel study](wheel-results.md), run the
commands above with **`--document --include-examples` on both wheels**.
Use three independent pairs. Score the reviewed proposals before owner
decisions. Preserve the automatic pre-pass descriptions for context.
Neither a fallback catalog description nor a rule card fills a missing
proposal. Keep the nine primary checks and the same strict scoring rule.

Use the same environment, fixture and layout as above. Give each pair a
new number. For example, these commands create the first pair.

```bash
for side in before after; do
  interpreter="$CONTROL"
  if [ "$side" = after ]; then interpreter="$CANDIDATE"; fi
  "$interpreter" -I dev_tools/check_documentation.py "$fixture" "$OUT/${side}1" \
    --bare --layout "$layout" --document --include-examples
done
```

Keep the automatic catalog and proposals separate. The administrator's
physical description may differ from a mapped semantic description.
Use `definitions.json` for reviewed proposal text, status, evidence and
review feedback. Compare the automatic catalog to the native export again
after the pass and check that no proposal was implicitly promoted.

Check these additional risks identified in the first study separately.
Each named binding receives its own score using the same rules for
unresolved, unsupported or vague text. Score the whole sentence even
when the main noun is accurate. A description can omit a statistic or
exception if it does not imply the opposite. These checks were selected
from the previous study, so they measure regression risk on a known
fixture. Never combine their totals with the nine primary checks.

| Binding | What a reader needs to learn |
| --- | --- |
| Artist.Name | A recorded credit label that allows non-musical entities. |
| Track.GenreId | The category assigned to a track, without invented or music-only subtypes. |
| Track.Composer | A composer credit that can be absent. |
| Customer.Company | A customer organization, without a universal presence or employment claim. |
| Customer.Phone | A customer telephone contact, without guaranteed presence or purpose. |
| Customer.City | The recorded city, without promising a fixed vocabulary or free entry. |
| Employee.ReportsTo | The employee's supervisor in the same hierarchy. Avoid implying every row has one. |
| Playlist | A collection of tracks. Do not imply a direct reference on the track or require a nonempty collection. |
| Playlist.PlaylistId | Identifies the playlist. Any stated membership path must respect the bridge. |
| PlaylistTrack | One playlist membership linking a playlist and a track. |
| Track.UnitPrice | The recorded catalog price for a track. |
| InvoiceLine.UnitPrice | The price per unit on this line, distinct in role from the catalog price. |
| InvoiceLine.Quantity | The number of units on the line, without a policy inferred from constant values. |
| Invoice.Total | Amount for the invoice, without a proven calculation or currency. |

## Verify the mechanisms separately

- **Representative evidence.** Count distinct categories covered by the old
  and new samples at the same binding. Confirm minority groups are present.
  Record full versus sampled scope, scan cost, suppressed fields and truncation.
- **Cross-table checks.** Trace the exact approved paths behind corrections.
  Check self-links and a two-key association. Pending and disabled links
  must contribute no evidence.
- **Evidence and uncertainty.** Count bindings with valid, in-scope citations.
  Manually check entailment independently of citation existence. Measure
  unsupported claims, caveats and abstentions. Suppression is not a failure
  when release policy forbids exposing a value.
- **Business rules.** Independently compute each observed equation at its
  stated grain. Count eligible groups, missing keys, nulls, mismatches, ties
  and coverage. Test alternative formulas, constant inputs, fanout and one
  counterexample. A fixture-wide match alone cannot establish business intent.
  An unconfirmed rule must never become an approved metric.
- **Second review.** Compare the first draft and final text separately.
  Count reviews attempted, completed, revised and withheld. Report residual
  errors and added latency. Test unknown IDs, ungrounded numbers, malformed
  responses and timeout fallback. Do not credit a review just for running.

## Independent release controls

Use unrelated generated schemas, randomized identifiers, changed order and
data, a minority category outside the first sample, nullable relationships,
duplicate display labels, non-unit factors, equal prices that later diverge,
different transaction and account locations, and a many-to-many bridge.
Change one fact at a time and confirm that unsupported claims disappear.
Include empty tables, restricted fields, malicious source text, ties,
time limits, canceled jobs, stale reviews and concurrent owner edits.
Run the wheel without the evaluator, fixture files or checkout on its import
path. Scan prompts and production changes for fixture-specific identifiers,
expected values and question wording. No benchmark-specific branches belong
in either the enrichment code or the prompts.
