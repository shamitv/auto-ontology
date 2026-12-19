<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Qwen documentation comparison with original identifiers

**19 December 2026 · Local py-ontology 1.4.0 wheel · Isolated prototype**

The refined prototype corrected **7 of 9 previously observed documentation
problems** and filled nine missing field descriptions. The built-in package
remains unchanged. Two checks still failed, and a separate review of the
remaining text found unsupported claims. The result supports implementing
the [plan](README.md) with deterministic checks and owner review.

[View all 75 definitions in the comparison CSV](comparison.csv) ·
[Read the scoring and release protocol](benchmark.md)

## Results at a glance

| Measurement | A · Wheel | B0 · Second wheel run | B1 · First prototype | B2 · Refined prototype |
| --- | ---: | ---: | ---: | ---: |
| Tables with text | 11/11 | 11/11 | 11/11 | 11/11 |
| Physical columns with text | 55/64 | 55/64 | 64/64 | 64/64 |
| Nonempty definitions | 66/75 | 66/75 | 75/75 | 75/75 |
| Known documentation risks cleared | 0/9 | 0/9 | 4/9 | 7/9 |
| Active directed relationships | 11/11 | 11/11 | 11 inherited | 11 inherited |
| Extra or pending links | 0 | 0 | 0 | 0 |

**The nine checks deliberately target previous failures.** A zero here says
nothing about the accuracy of the other 66 definitions. We judged the
definitions manually against the SQL and actual rows, using the same criteria
for each output. We did not assign a global accuracy percentage. A nonempty
definition counts for coverage even if its meaning remains uncertain.

The CSV has one record per physical binding. An empty column name identifies
a table. `before` and `second_control` are the independent installed-wheel
runs. `first` and `refined` are the two prototype outputs. Empty check cells
mean unscored. The last prototype's `basis`, `review` and `cited_ids` are
per-table evidence references. T denotes the table, C a field, L an active
link, D a linked distribution, R a grouped rule and V a pairwise check.
A valid ID is weaker evidence than a citation that actually supports a claim.

## What changed

| Binding | Wheel issue in both controls | B1 | B2 | Source evidence and judgment |
| --- | --- | --- | --- | --- |
| Track | Limited to music or audio | Pass | Pass | 214 of 3,503 rows are video. Both prototypes include video. |
| Track.Bytes | Audio-only file size | Pass | Pass | The same field measures video files. The final definition says file size in bytes. |
| Album | Limited to music albums | Miss | Pass | Video tracks span 13 albums. The final description allows a collection of tracks and its title definition includes TV seasons. |
| Artist | Limited to musicians and bands | Miss | Miss | The final text broadens the credit but invents an intermediate join. Tracks point directly to albums. Seven artist records are linked to video content. |
| Genre | Music-only interpretation | Pass | Pass | The 25 categories include TV Shows, Comedy and Drama. The final definition allows general categories. |
| Customer.Country | All values called full country names | Miss | Pass | 13 of 59 values are USA. The refined version explicitly allows mixed styles. |
| Customer.State | All values called abbreviations | Pass | Pass | Dublin occurs once and 29 values are null. The final text allows both short and written-out values. |
| Employee.Address | Assumed to be a workplace | Miss | Pass | The recorded address has no documented purpose. The final version leaves that purpose open. |
| Invoice.BillingCountry | Correct billing role, incorrect full-name assertion | Miss | Miss | The refined text still says full names. 91 of 412 entries are USA. |

No targeted check regressed from B1 to B2. B1 and B2 never changed the
underlying catalog, relationships, stored SQL or the user's installed wheel.
B2 was designed after inspecting B1 errors and used the same B0 source, so
it is a development result. Generalization still needs an independent test.

## The five experiments

### 1. Representative sampling

Both wheel runs retained two of five media-type IDs in the track sample,
five of 25 genre labels and five abbreviated customer regions. The prototype
counted each eligible category on the read-only copy, covering all five
media types, 25 genre labels and the unabridged region. For larger numeric
domains it collected extrema, common values and infrequent values. B2 added
text-shape counts and category-specific examples. The current wheel already
had USA in the customer country sample. Some mistakes persist even with
relevant evidence present.

### 2. Cross-table validation

We resolved each link to physical columns using the native semantic
attributes, checked that the link was enabled and verified, and independently
checked unique targets and non-null child coverage. The lookup distributions
reached related collections and credits along paths up to three edges. B2
added representative labels per category on those paths. Merely passing
the aggregate counts in B1 left two related entities described too narrowly.

The dictionary now explains the manager self-link and the association row
connecting an item to a playlist. There are 8,715 memberships referencing
14 of 18 playlists. Nine previously blank fields were stored as relationships
without their own field prose. Both prototype passes wrote a separate
definition for each in the comparison output.

### 3. Evidence-based definitions

B1 received the old descriptions and marked all 75 definitions observed,
including interpretations it could not verify. B2 omitted the previous
machine prose and kept measurements separate from interpretations. It
returned 74 inferred descriptions and marked the invoice line table
unresolved despite providing text. All 75 outputs referenced existing
in-scope records. Some claims still cited the wrong kind of evidence.

B2 retained the difference between the catalog price and the price charged
on a line. It also noted non-unique track names and missing composer credits.
There are 3,257 distinct titles and 977 missing composer values. Remaining
problems include a new assumption that a customer address is a billing
address, an unsupported claim about an enforced vocabulary, and nine fields
described as primary keys despite the absence of declarations. Logical
uniqueness is plausible, but observed uniqueness cannot prove enforcement.

### 4. Business rules and counterexamples

Neither wheel export contained SQL attributes or custom analyses. The
prototype enumerated sums and products of two numeric inputs on active links,
grouped child rows once per parent, and compared decimal values with an
absolute tolerance of 0.000001. It retained families with at least one
alternative matching half of the comparable groups or more. This
candidate filter applies only to the small experiment. Publication requires
independent review.

| Tested relationship | Independent result | Safe interpretation |
| --- | --- | --- |
| Invoice total versus sum of line unit prices | 412/412 groups match | Consistent on this snapshot |
| Invoice total versus sum of unit price times quantity | 412/412 groups match | Equally consistent because all 2,240 quantities equal one |
| Catalog price versus sum of billed prices per item | 256 mismatches among 1,984 items with sales, 1,519 without sales | Reject a universal grouped rule |
| Catalog price versus charged price on each individual line | 2,240/2,240 pairs match | Current agreement cannot guarantee future equality |

B1 incorrectly asserted that individual charged prices differed from catalog
prices. All 256 grouped mismatches involved items billed twice. B2 tested
equally named numeric fields at the child-row grain, carried the aggregate
counterexamples in the audit and only exposed complete matches and ties as
candidate rules. It corrected that statement. The total formula remains
ambiguous. No model output was published as an executable metric.

### 5. Independent Qwen review

| Outcome | B1 | B2 |
| --- | ---: | ---: |
| Definitions submitted / returned | 75/75 | 75/75 |
| Accepted / revision requested / withheld | 72 / 3 / 0 | 73 / 2 / 0 |
| Actual text changes | 3 | 0 |
| Targeted score before → after review | 4/9 → 4/9 | 7/9 → 7/9 |
| Author + reviewer calls | 11 + 11 | 11 + 11 |
| Additional input / output tokens | 34,825 / 6,921 | 35,237 / 8,825 |
| Additional model wall time | 23.45 s | 27.47 s |

B1 removed three unsupported formatting assumptions. B2 requested revisions
to Album.Title and Customer.Company, then repeated their text, basis and
references unchanged. Both reviewers missed remaining mistakes. The gains
on the targeted checks occurred in the drafts. There is no evidence here
that a second call alone improves that score. The plan includes unchanged
revision detection, stronger checks on claim support and human escalation.

## Reproduction record

- Two independently created source files were rebuilt from the repository
  [SQL](../../../dev_tools/fixtures/sql/chinook.sql), with the same unmasked
  column order as scenario A of the earlier benchmark. Both contained 15,607
  rows across 11 tables, 64 columns, and no declared types, constraints, keys,
  indexes, views or triggers. Direct comparison of every row in original
  column order and source hash checks passed. Masked identifiers were excluded.
- Both fresh instances ran Python 3.12 and installed wheel 1.4.0 built from
  `01cf2685` on branch `feat/pypi-package`. Installed Python modules matched
  the wheel. Both used `Qwen4-35B-A3B-Uncensored-NVFP4` in both generation roles
  and `nemotron-3-embed-1b` for embeddings with reranking disabled.
  The two instance directories were empty at startup. Neither had prior
  model data, approvals or chat sessions. After compilation both had zero
  conversations. Readiness took 95.5 and 85.1 seconds respectively, with some
  concurrent activity. The timing difference is not an optimization result.
- The standalone service exported native YAML over an authenticated local
  connection. Each arm's 11 directed relationships matched the keys in the
  evaluator's separate original schema exactly. Each table's term provided
  its definition. Column text came from mapped attributes first, then the
  physical description if necessary.
- Both prototypes worked outside the package using only the second instance's
  export and its read-only source. B1 used the draft text. B2 started afresh
  from its physical bindings and evidence without B1 or B0 prose. Each used
  one structured author request and one new reviewer request per table, a
  maximum of three in flight, temperature zero, a 5,500-token output cap
  and thinking requested off. Timings and token counts cover the extra
  calls only. A single trial cannot separate the effects of each prompt or
  evidence change.
- All **19 synthetic controls** passed outside the package. Twelve exercised
  grouped rule discovery and seven exercised evidence handling, including
  a minority at row 1,002, reversed insert order, two- and three-edge paths,
  omitted links, duplicate targets, a missing value and opposing row and
  group comparisons. These controls used unrelated schemas.
- The isolated experiment is limited to small public SQLite data, a single
  schema and simple keys. It uses a name filter for some sensitive values.
  It does not implement production privacy, authorization, durable edits,
  job recovery, deployed UI, export changes or a release benchmark. We ran
  no chat suite or Snowflake deployment in this documentation experiment.

| SHA-256 | Digest |
| --- | --- |
| Installed wheel archive | `908394b7e284623951c609b9dacfc236f574b46bcfc043959d22c8c3149909a5` |
| Both rebuilt source files | `c8e9cebc6e6df2ef85dc50fc71bd9cfa8f1ffed86ce18fd3445af96f2202e7bd` |
| A native export | `3d28daf3799a8e26a6423bb251e7c0b8bec7735d01d1409ad98c146bccaa8937` |
| B0 native export | `80618dc01c067abe95a2c60afbd31d296a3c869a67a714570b79f0343b46cb6b` |
