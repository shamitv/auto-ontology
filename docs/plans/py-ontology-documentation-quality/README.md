<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Database documentation and export quality in py-ontology

Database owners should be able to connect a database, review how its data
is used and export documentation that preserves its structure and meaning.
This plan covers the standalone Python package installed in a virtual environment.

[Eight implementation phases](implementation-plan.md) · [Qwen comparison protocol](benchmark.md)

**[Billing postal results](postal-role/results.md).**
Both wheels passed the three fresh Qwen billing checks. In controlled
replays the [revised correction path](postal-role/investigation.md)
resolved all seven earlier misses and preserved 77 clear billing and
shipping descriptions. The revised wheel had complete base coverage
and passed 69/69 reviewed definition checks on each database.

**[Earlier delivery recipient results](recipient-role/results.md).**
Qwen identified the recipient and both projections in all three fresh
Northwind comparisons on both wheels. [Controlled replays](recipient-role/investigation.md)
confirmed that the final wheel blocks the earlier ambiguous wording.
It passed 69/69 reviewed definition checks on each database. One
unscored Chinook postal field remained unresolved in one run.

**[Earlier inventory direction results](stock-direction/results.md).**
With the [new evidence checks](stock-direction/investigation.md), Qwen
supported a qualified replenishment interpretation in all three fresh
Northwind runs. Reviewed definition scores rose from 66/69 to 68/69.
One ambiguous recipient name also reached two views. Chinook stayed
at 69/69 after review.

**[Earlier Customer and address review results](consistent-review/results.md).**
The Customer glossary concept and Customers.Region passed all three
fresh Qwen comparisons on both wheels. The [focused tests](consistent-review/investigation.md)
show how the package handles unsupported assignments and vague geographic
descriptions. The final wheel passed 69/69 Chinook and 66/69 Northwind
definition checks. The open inventory question prompted the follow-up.

**[Earlier glossary and business role results](glossary-and-roles/results.md).**
Shippers and Customer passed all three fresh Qwen comparisons. Negative
Northwind glossary votes fell from eight to zero. One Customer glossary
vote and one Northwind region description prompted the follow-up. The
[investigation](glossary-and-roles/investigation.md) reproduces the earlier
calculation failure and traces the two table descriptions to their evidence.

**[Previous follow-up on both databases](follow-up/results.md).** The revised
wheel passed 22/23 Northwind and 23/23 Chinook definition checks in each
of three fresh comparisons. It recovered two definitions across the pairs.
Inventory direction still needs owner input. The report also records a
missed glossary role and weaker table wording outside the fixed lists.

**[Northwind regression follow-up](regressions/results.md).** Three new
comparisons with names and DDL intact improved primary definitions from
6/9 to 9/9 and view field descriptions from 92/102 to 102/102 in every
pair. The additional checks were mixed. The [investigation](regressions/investigation.md)
explains the changes and the report records remaining misses on both databases.

**Implemented and evaluated on SQLite.** The [12 fresh Qwen runs](results.md)
showed stronger view descriptions and complete structural exports. The
candidate missed one more primary Northwind definition per pair. See the
[installed-wheel checks and build hashes](validation.md) for the exact
artifacts, test conditions and limitations.

The owner connects a SQLite database once. The package builds a queryable
catalog, then prepares definitions and linked concepts for review. The
owner sees which claims come from SQL, which come from observations and
which still need a decision. A download must preserve the eligible schema
and disclose any limits on glossary links or object mappings.

## Delivery sequence

| Phase | Outcome |
| --- | --- |
| 1 | Freeze the control wheel, comparison inputs and checks before changing the package. |
| 2 | Give the documentation worker a common interface for metadata and evidence, starting with SQLite. |
| 3 | Explain view rows, dependencies, filters, formulas and grouping from the SQL. |
| 4 | Distinguish measures by where they are recorded, what they measure and how they are used. |
| 5 | Generate business concepts across tables and views and let owners approve them independently. |
| 6 | Preserve eligible structure in native and Apache Ossie exports. Show format limits before download. |
| 7 | Start drafting automatically on new SQLite connections and keep the indexed catalog available. |
| 8 | Verify the installed distribution and compare it with the control in 12 fresh Qwen runs. |

## In scope

1. **SQL views.** Explain what each row represents, where fields come from
   and how joins, filters, calculations and grouping affect results.
2. **Measures.** Distinguish catalog prices from transaction prices, rates
   from amounts and incoming stock from sales. Identify what the evidence
   leaves uncertain.
3. **Apache Ossie export.** Preserve junction tables, their fields and
   directed links. Handle quoted identifiers through conversion to Snowflake
   Cortex and check for losses against the native catalog. Warn about
   unsupported glossary links or object mappings. Block structural loss.
4. **Onboarding.** Start documentation automatically in the background
   after a new connection is saved. Ask separately before sending eligible
   sample values to the model.
5. **Business glossary.** Generate linked business concepts across tables
   and views. Give owners an independent approval decision for each concept,
   including its definition, relationships and supporting evidence.

## What happens when an owner connects a database

**Automatic generation is the default for new SQLite connections.** The
owner saves the connection once. After ingestion and compilation, the package
starts the documentation pass without a second setup step. Testing a
connection alone should leave the database unregistered.

**Example sharing is a separate choice.** The documentation pass starts
with identifiers and permitted summaries. Only an explicit choice adds
eligible examples. Explain that this setting applies to the documentation
pass. Ordinary ingestion and chat have separate data handling.

**Review stays with the owner.** Preserve the [existing review workflow](../py-ontology/local-api.md#review-a-sqlite-data-dictionary).
The owner can compare proposals with the current text and approve, edit,
reject or restore individual definitions. Automatic generation does not
grant publication approval.

### Proposed implementation and checks

| Step | Package change | How to verify it |
| --- | --- | --- |
| Register | Record any explicit choice with the [saved source](../../../py_ontology/web/sources.py) and pending ingestion. Resolve the default for both saved and startup sources before launching a worker, once the model and scope are known. Keep policy separate from credentials. | Test UI, API and Python startup. A failed test or save creates no job. A successful save creates one. Preserve prior opt-outs. |
| Schedule | Have the [job manager](../../../py_ontology/_jobs.py) start one pass for the compiled source revision. Show progress, skipped work and retry options in the UI. | Restart mid-run, repeat a save and retry a failed batch. Check that completed work survives and the same revision does not run twice. |
| Protect consent | Bind example consent to the [source and model configuration](../../../py_ontology/documentation/policy.py). Clear stale consent on deletion or identity change. Keep an explicit disable choice across restarts. | Inspect documentation requests with examples off and on. Replace the model, narrow the scope, then delete and recreate a connection with the same name. |
| Preserve availability | Build and verify the index first. Track dictionary progress separately so the indexed catalog can serve queries during drafting. Reindex when approved text changes. | Delay or fail the model review. Verify the indexed catalog stays usable and no draft leaks into an export. |

The original worker ran the additional SQLite pass before indexing.
The [revised worker](../../../py_ontology/_worker.py) indexes first so
the catalog can serve queries while the documentation pass runs.

## Source support

**SQLite comes first.** All five improvements apply to SQLite sources in
this release. Keep the application store on SQLite and preserve ordinary
compilation for [other source engines](../../../py_ontology/_sources.py).
The installed wheel must work in a virtual environment without containers
or a separate database service.

**Keep the documentation logic reusable.** A new connector should supply
metadata and observations in the same form as the SQLite connector. It
should be possible to reuse the review, glossary and export logic without
adding a new set of prompts for each engine.

### Proposed connector interface

| Responsibility | SQLite implementation | Shared behavior |
| --- | --- | --- |
| Identify objects | Read the schema, table or view kind, ordered columns, keys and SQL dialect from the [connector](../../../auto_ontology/connectors/sqlite.py). | Pass stable catalog IDs and separate database, schema, object and column names. Never split a qualified name on dots. |
| Collect evidence | Keep SQLite metadata queries, quoting, type handling, read limits and cancellation in the [snapshot reader](../../../py_ontology/documentation/_snapshot.py). Supply permitted view definitions for local analysis. | Apply visibility rules before analysis. Distinguish declared facts, observations, inferences and gaps. Only scoped summaries and consented examples can reach the model. |
| Detect change | Preserve the [existing file and write-ahead log checks](../../../auto_ontology/dal/documentation.py). Include view definitions and dependencies in the revision check. | Recheck source, scope and evidence versions before applying decisions. A change invalidates affected drafts even if column names stayed the same. |
| Report capabilities | Advertise support for metadata, view definitions and bounded profiling independently. | If a capability is absent, explain what could not be verified. Do not guess from object names or grant new source privileges. |

Verify the interface with an in-memory test double and a SQLite integration
test. Feed both the same permitted metadata and observations. Check that
the shared layer reaches the same conclusions. Repeat with a missing view
definition, a restricted dependency, an empty table and a changed source.
Give the test double two schemas containing objects with identical names.
Verify that [pipeline inputs](../../../py_ontology/documentation/pipeline.py)
preserve their distinct IDs. Test an embedded quote in a SQLite identifier
from metadata lookup through the exported file.

Rename and reorder unrelated test objects to catch assumptions about names
or positions. Keep sample-specific expectations in the evaluator.

## What SQL and data can establish

**View definitions take precedence over suggestive labels.** A view that
selects a distinct set of accounts in a date range lists accounts. A title
containing “quarterly” cannot establish that it groups results by quarter.
Show the row meaning, source fields, filters, joins and calculations together.
Flag any part that cannot be resolved within the owner's access.

**Keep measures in context.** A unit price on a listed item and a price on
a transaction can have the same name and different values. Describe each
where it occurs. Use formulas to distinguish fractions from amounts. If
inventory direction or currency remains uncertain, show what the owner
needs to confirm. A matching total by itself cannot establish policy.

## Linked business concepts

Consider a fee schedule, a ledger and a reporting view. Each has a field
called `amount`. The schedule lists a standard fee. The ledger records
what was charged. The view totals charges for a month. Shared spelling
alone cannot establish a common meaning.

**The owner reviews a concept independently of its fields.** The owner
can approve “Fee charged” and its supporting links without rewriting
any local field description. The proposed review would show the following
distinctions when supported by evidence.

| Entry | Meaning | Evidence the owner can check |
| --- | --- | --- |
| Fee charged | Amount recorded for one charge | The ledger field and the row it describes |
| Monthly charges | Sum of individual charges in a month | A view groups by month and sums the ledger field |
| Scheduled fee | Standard amount listed for a service | A separate schedule and any observed differences from actual charges |

The first two concepts have a derivation link. They describe different
levels of detail. A name match or a single matching snapshot cannot
establish that the scheduled and actual fees are interchangeable.
This example illustrates review behavior. No wording or schema from an
example belongs in the package's decision rules.

### Proposed generation and review workflow

1. **Find candidates within one source.** Start from permitted catalog
   objects, active relationships, view expressions and measure checks.
   Group related records using their IDs. Use labels to suggest a match,
   then require evidence for each proposed link. Keep competing meanings
   separate when the evidence conflicts.
2. **Draft and check.** Give the author and reviewer only relevant facts.
   Request a name, a concise definition, what one observation represents,
   any known unit, and links to fields, views or other concepts. Distinguish
   “recorded in”, “derived from” and “related to”. Validate every reference
   against the allowed IDs. Mark unsupported claims unresolved.
3. **Save versions.** Add a [local SQLite migration](../../../auto_ontology/dal/migrations_sqlite/)
   for concept identities, revisions, links and decisions. Keep the approved
   revision separate from [replaceable draft batches](../../../auto_ontology/dal/application.py).
   Retain supporting evidence IDs and sanitized observations with the
   revision so a refresh cannot erase its history.
4. **Review in the packaged UI.** Add a searchable Concepts section to
   [Documentation](../../../frontend/standalone/documentation/). Show the
   current definition, proposed changes, links, uncertainties and sources
   together. Let the owner edit wording, remove unsupported links, approve,
   reject or restore a revision. Link approved entries from relevant
   catalog pages without changing protected terms.
5. **Publish safely.** Extend the [FastAPI documentation routes](../../../py_ontology/web/documentation.py)
   with concept reads and decisions. Check source visibility, current
   dependencies and expected draft and approved versions in one transaction.
   Reject concurrent or stale decisions with HTTP 409. Restrict decisions
   to administrators. Readers with access see current approved text only.
   Concept approval creates no executable metric, SQL, join or certification.
   Update the [permission list](../../../py_ontology/web/permissions.json)
   and [standalone API specification](../../openapi/py-ontology-api.json)
   together. Verify both permitted access and denials against the installed wheel.

| Event | Expected result |
| --- | --- |
| Refresh proposes different wording | Keep the approved version visible while its evidence remains valid. Compare both versions in review. |
| Owner rejects the new version | Preserve the prior approval. Do not change the source fields. |
| A referenced view changes or a link is disabled | Mark dependent content stale. Preserve history for authorized review. Exclude stale claims from new exports. |
| A reader loses access to a source or dependency | Hide affected concepts, links and evidence from lists, detail pages, search and downloads. |
| A view has no reliable object key | Keep the definition and its derivation. Never invent a key to obtain a mapping. |

Test the fee example with different names and a second schema where the
same field names have unrelated roles. Cover conflicting units, alternate
aggregation paths, rejected revisions, simultaneous approvals, a restart
and restoration after refresh. Inspect the persisted catalog and downloads
after each decision.

### Model budget

The previous intact Northwind run used 98 calls and 309,613 reported
tokens. The [dictionary reviewer](../../../py_ontology/documentation/review.py)
currently allows 120 calls and 320,000 tokens. A separate author and review
call for every concept would quickly consume the remaining budget.

Propose grouping related candidates and sending each batch only the facts
needed for those entries. Reserve space for review and retries. Checkpoint
finished work, report incomplete stages and resume only against the same
source and policy revision. Measure usage by stage in the comparison.

## Export policy

**Keep the glossary independent of physical datasets.** The current
[model converter](../../../auto_ontology/server/model_interchange/service.py)
selects one table when a term spans several tables. Using that shortcut
for a linked concept could discard its other fields. Instead, preserve
each eligible table and view as a dataset and describe the concept
separately. Leave the source catalog unchanged.

| Destination | What to preserve | How to check |
| --- | --- | --- |
| Native documentation YAML | Current approved concepts, definitions and typed links in a versioned glossary section under the existing documentation marker. Use portable identifiers and qualified source references. | Export and reimport into an isolated compatible catalog. Verify link targets and stage imported concepts for local review. An imported approval must never overwrite a local decision. |
| Apache Ossie ZIP | Keep the three existing files. Use standard datasets, fields, relationships and supported ontology mappings. Keep the approved glossary in the [embedded native document](../../../auto_ontology/_vendor/ossie/native_converter.py) for readers that support it. | Check the standard model independently of its extension. Reopen the ZIP with the package. Test missing or altered extensions and conflicting names. A documentation import must never replace the catalog. |
| Offline Cortex conversion | Verify tables, fields, supported descriptions and directed relationships in the output. The tested converter discards package extensions. A glossary relationship stored only there will not appear in Cortex. | Run the pinned converter on the unedited semantic model. Record omitted content, altered identifiers, changed field roles and warnings. Check the output itself even when the command succeeds. |

Build one list of eligible objects, approved content and active links for
both preflight and download. Recheck the revision before export. Exclude
drafts, restricted dependencies, private examples, internal evidence and
reviewer details from all representations, including the embedded copy.
Never convert an unapproved relationship into a usable join.

### When to warn and when to block

A reporting view can have useful fields and a verified calculation without
a key that identifies each row. The [Ossie mapping builder](../../../auto_ontology/_vendor/ossie/ontology.py)
needs a valid identity to populate objects. A package can preserve the
view as a dataset and explain why no object mapping exists.

| Decision | What an owner sees |
| --- | --- |
| Allow with explicit warnings | Identify each unsupported glossary link or object mapping and the affected destination. Explain what remains in the package. Offer native YAML with the complete eligible glossary. |
| Block the affected download | Identify any missing eligible table, view, column, key or relationship. Also block invalid output, reversed joins, collisions and unsafe disclosures. Show a safe reason and any valid alternative. |

Enforce the same rules at the download endpoint if a caller skips the UI.
Check the files the package generates. Evaluate the external Cortex
conversion separately in the release tests. A structural loss there fails
the Cortex check even if the original Ossie download is valid.

## Before and after comparison

Compare the current and revised installed wheels with Qwen on fresh
Chinook and Northwind databases. Preserve original names, data, column
order and all DDL. The [comparison protocol](benchmark.md) proposes
three independent pairs per database. It scores the initial catalog,
pending drafts, approved content and exports separately.

Keep all reference answers, fixture-specific checks and expected counts
in the evaluator. The package may see names and SQL through normal source
inspection. Its prompts and implementation must contain no rules, example
answers or exceptions written for either database.

The earlier intact runs informed this design. The [comparison](results.md)
uses fresh measurements of both wheels and reports improvements, remaining
errors, regressions and costs.
