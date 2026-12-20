<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Why two reviewed definitions varied

[Earlier results](../glossary-and-roles/results.md) · [Benchmark](../benchmark.md)

## An assignment lost its evidence between two reviews

In the [previous study](../glossary-and-roles/link-review.csv) the three
Chinook table reviews accepted the same definition, “One customer with
an assigned support rep.” A second review checked its interpretation as
a linked glossary concept. That review accepted the table concept twice
and declined it once. It accepted the related field concept three times.

All three glossary requests had the same message hash. The refusal came
from a valid model response. The logs rule out slot reordering, a missing
answer, a failed request and a budget gap. A boolean vote cannot reveal
why Qwen declined that one draft.

The original table reviewer had the direct link and population counts.
The glossary reviewer received the definition, row grain and directed
paths. It lacked the counts that supported an assignment at this grain.
All 59 customer records had a non-null reference to a single employee.
Only three of eight employees were referenced. Those unused employees
do not contradict an assignment on the referencing record.

### Change to the package

[Concept assembly](../../../../py_ontology/documentation/concepts.py)
now carries the role derived from the reference name and a small set of
verified facts into [link review](../../../../py_ontology/documentation/concept_review.py).
The evidence must come from the exact link cited by the table proposal,
with a full scan, unambiguous direction, complete child matches, unique
parent keys and no null or orphan keys. A declared link alone cannot
supply this evidence. Neither a partial match nor a similarly named
field on another object qualifies. No example values or local IDs are
needed. Changes to the evidence change the review checkpoint.

The independent model decision remains mandatory. The package keeps an
explicit rejection unresolved, including on resume. An approval still
requires the owner's separate action. The [tests](../../../../dev_tools/tests/test_linked_concepts.py)
cover a role recorded on an unrelated team, changed keys, missing
references, duplicate parents, partial matches and a negative vote.

### Focused checks outside the scored runs

We reconstructed the earlier two-slot request and verified its message
hash against the earlier capture. We alternated the old and revised
requests 12 times each, with the same Qwen model, temperature zero and
reasoning disabled. In four additional revised requests we replaced the
assigned support role with an unsupported payroll role. We recorded one
model response per request and applied no results to a database.

| Input | Accepted table concept by Qwen alone | Accepted field concept by Qwen alone |
| --- | ---: | ---: |
| Earlier request | 12/12 | 12/12 |
| Revised evidence | 12/12 | 12/12 |
| Revised evidence, incorrect assignment | 3/4 | 4/4 |

The replay alone did not reproduce the earlier negative vote. It did
expose a different risk. The model could accept a role unrelated to the
key. The package now checks explicit assignment wording against the role
words in the identifier during both [dictionary validation](../../../../py_ontology/documentation/grounding.py)
and glossary assembly. It permits a shortened token to be spelled out
and keeps the qualifiers in order. The final installed wheel rejected
the substituted assignment in all four cases, leaving the concept
unresolved, and allowed the correct definition to proceed to independent
review. The check covers explicit assignment phrases. It cannot detect
every misleading paraphrase or guarantee repeatable model decisions.

## A format correction removed the geographic meaning

In the earlier Northwind failure the reviewer replaced the definition
of `Customers.Region` with “Region of the customer.” It cited mixed
formats and an unsupported subtype. Of 93 records, 62 lacked a value.
The remaining 31 had 25 short uppercase strings and six longer or
mixed-case strings. The evidence supports a geographic role without
assuming that all strings are codes or names.

The first dictionary batch ended at this field. It included the address
and city fields. The postal and country fields arrived in a later batch.
The validator checked format claims but accepted a revision that reduced
the meaning to the physical label. The same wording reached two direct
view projections.

[Address context](../../../../py_ontology/documentation/addresses.py)
now considers the visible column names together before splitting the
table into batches. It looks for one candidate subdivision with matching
locality, country and address or postal fields. Qualifiers must agree.
An unrelated operational region, conflicting subdivisions, a key,
a measure, a restricted target or incomplete profile does not qualify.
Only the companion identifiers accompany the role. No address values
are copied across batches.

[Draft and review](../../../../py_ontology/documentation/review.py)
both check for geographic meaning. A disputed correction can use a
short local alternative, which still needs an independent vote. Snapshot
observations about missing values stay separate. Direct projections can
reuse reviewed source meaning without carrying over the source null count.

We ran the validators from both installed wheels on the same original
schema and four descriptions. This isolates the rule change from Qwen
variability.

| Wording | Earlier validator | Revised validator |
| --- | --- | --- |
| Region of the customer. | Allowed | Flagged as vague |
| Region code of the recorded address. | Allowed | Flagged as assuming one representation |
| Geographic subdivision of the recorded address. | Allowed | Allowed |
| Region or state of the customer's location. | Allowed | Allowed |

[Additional tests](../../../../dev_tools/tests/test_documentation_addresses.py)
use other schemas, wide batches, mismatched prefixes, mixed strings,
nullable columns, a declared foreign key, restricted data and reviewer
rewrites. The address role is inferred from context and still needs
owner judgment if local usage differs.

### Two checks on a different schema

The first revision grouped the right fields but could still suggest
the same prose for two addresses on one record. With separate billing
and shipping groups, its validator allowed the shipping district to
describe the billing district. The final revision retains the qualifier
in the suggested definition and checks it again after review. Each of
the two suggestions passes for its own field and fails for the other.

The earlier rule also interpreted any use of “or” as uncertainty about
the format. On mixed text it accepted “State or province code of the
site address.” The alternatives in that phrase concern the subdivision.
The final validator flags it and accepts “Province name or code of the
site address.” These are conservative English wording checks. Unusual
synonyms and abbreviations may still need human review.
