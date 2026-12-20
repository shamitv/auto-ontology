<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# What remained after the first documentation fixes

The [previous comparison](../regressions/results.md) found a lost name
qualifier, a table description borrowed from a view, a withheld address
and descriptions that narrowed a collection and its credits. It also
exposed a gap between knowing that two counts are distinct and knowing
which way inventory moves. The changes below apply to the installed
Python package. Only the evaluation uses the two public samples.

## Evidence and remedies

| Symptom | What failed | Change in the package |
| --- | --- | --- |
| A customer company became a generic customer name | The check matched only a short sentence. “Recorded on this customer record” let the same claim through. | [Field roles](../../../../py_ontology/documentation/roles.py) identify definitions that contain only the record label and generic storage words. Synonyms that explain a role can still pass. |
| Categories described a filtered list | The first qualifying child in sorted order was a 69-row view. The underlying table had 77 products. Both reached all eight categories. | [Scope](../../../../py_ontology/documentation/provider.py) retains declaration provenance. [Evidence collection](../../../../py_ontology/documentation/evidence.py) marks view edges. A base role excludes those edges, prefers a single checked declaration over inferred alternatives and declines a tie. |
| An address was withheld | Repeated attempts added a location subtype without access to the values. | A [bounded retry](../../../../py_ontology/documentation/review.py) can offer the neutral local role for a restricted address or preserve an explicit name qualifier. It needs independent confirmation. No example or expanded permission is involved. |
| The collection became music-only and the credit implied performance | Qualifiers after the noun escaped the original check. A link to a generic identifier establishes an association. | [Grounding](../../../../py_ontology/documentation/grounding.py) checks for overlapping groups of child records that cover the parent population. It challenges unsupported domain qualifiers and offers a neutral reference description. |
| A quantity had only a clarification question | The last step replaced the whole draft with its uncertainty. | [Measure handling](../../../../py_ontology/documentation/measures.py) can describe an ordered, reserved or pending quantity alongside a separately stored stock count. It cites both fields and retains the question and unresolved status. |

The dictionary revision changed from `dictionary-12` to `dictionary-14`.
These are bounded English-language checks. They cannot verify arbitrary
paraphrases, and a checked relationship alone does not establish a policy.

## Additional findings during the comparison

- When the parent and child share a price, a plural table name triggered
  a suggestion that gave only the storage location. The revision describes
  the price on a single record. For a child measure it names an associated
  item only when one comparison uses a verified base link covering all
  records and the identifier can safely be used in prose. The check also
  applies to replacement text from the reviewer.
- A parent with no children on some rows lost its meaning when the draft
  only called it an endpoint of an association. The fallback can now
  describe the set of peers and allow an empty set when there is one
  checked bridge, the pairs are complete and distinct and some parents
  have multiple peers. A model must review that alternative before it
  becomes a proposal. Competing base links disable the fallback.

## Tests and comparison

Synthetic tests cover [role selection](../../../../dev_tools/tests/test_documentation_roles.py),
[restricted fields and refusals](../../../../dev_tools/tests/test_definition_qualifiers.py),
[scope](../../../../dev_tools/tests/test_documentation_grounding.py) and
[ambiguous quantities](../../../../dev_tools/tests/test_documentation_measures.py).
They use other schemas and include negative cases with tied links, hidden
fields, partial populations and a negative final vote.

Use the [same primary and additional lists, view checks, glossary paths
and decisions](../benchmark.md) as the [previous study](../regressions/validation.md).
Score before any owner edits. Count unresolved entries as misses even
when their explanation becomes more helpful. Inspect these two additional
roles separately, outside the original denominators.

- A category should group products, without depending on the name,
  filter or order of a derived view.
- The album reference should identify an associated artist or credited
  entity. It must allow a show credit without implying a performance.

Compare three pairs on **each** source. Run the two databases alongside
each other. The intended sequence alternated the two builds by pair.
The [build record](validation.md) explains the actual order after two
corrections and which intermediate outputs are separate. Use a new installed environment, catalog,
source copy, output directory and session for each capture. Preserve names,
DDL, view SQL and values. Check source fingerprints and installed files,
then inspect decisions, viewer readback, native and Apache Ossie exports,
fresh reimports and offline Cortex conversion. Compare cost separately
because both workers share the model services.
