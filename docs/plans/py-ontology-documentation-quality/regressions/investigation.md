<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Why reviewed definitions disappeared or lost meaning

The [original comparison](../results.md) showed a one-point loss on the
nine Northwind primary checks in each pair. In pairs 1 and 2 the candidate
restated a field name. In pair 3 it withheld a line-item definition. Other
problems affected both builds, including unsupported claims about delivery
addresses and missing dates. A stronger model alone would still encounter
gaps in the evidence supplied by the package.

The investigation used the saved proposals, verification issues, scoped
evidence, SQL and value distributions. The original private observer kept
timings and token counts. It did not retain individual reviewer replies.
For contradictory decisions, the stored reason identifies the failing
check but cannot distinguish a conflicting replacement, an issue returned
alongside acceptance or an invalid citation.

## Where information was lost

| Location | Evidence from the intact databases | Cause and correction |
| --- | --- | --- |
| Text measurements | The 77 product rows contain 70 distinct descriptions of counts or sizes. The proposed wording repeated the field label. | Profiles above the 32-category limit retained text length and shape without identifying the quantity. The [profiler](../../../../py_ontology/documentation/_snapshot.py) now summarizes count and size patterns locally. [Quantity checks](../../../../py_ontology/documentation/quantities.py) use that summary with the identifier to check the proposal and any replacement. |
| Missing observations | The reviewer inferred an order had yet to ship when its date was missing on 21 rows. | A null count only establishes absence. [Field checks](../../../../py_ontology/documentation/grounding.py) challenge causal interpretations while keeping the separate observation about missing data. |
| Restricted fields | A street-only claim excluded nine PO boxes. The model had no permission to read the addresses. | Retain the restriction. Reject common address subtypes unsupported by the identifier and request a description of the field's purpose. |
| Table definitions | The original candidate withheld the orders table three times. Other tables failed the join or conflicting-acceptance checks. | A shared attribute of several parents was presented as a classification by parent. [Role generation](../../../../py_ontology/documentation/roles.py) checks the observed parent count and offers a shorter interpretation on retry from a checked lookup, complete pair or directly observed association. |
| Inconsistent review | A conflicting acceptance also withheld an artist lookup twice. | A contradictory acceptance still fails. On a locally valid redraft the [reviewer](../../../../py_ontology/documentation/review.py) can make one independent boolean decision using the original evidence and remaining budget. A prior refusal, failed local check, invalid response or missing vote cannot authorize the text. |
| View descriptions | Ten field descriptions per run named the input but omitted its meaning. The invoice view lost one row description despite verified joins. | [View analysis](../../../../py_ontology/documentation/views.py) tracks unchanged values, distinct union labels and key-preserving joins. [View review](../../../../py_ontology/documentation/view_review.py) checks eligible source definitions again in the context of the view. It excludes source-specific coverage notes and leaves transformed values to expression analysis. |

The initial control run here reproduced the missing-date, address and
unit-description problems and withheld both the orders and products
tables. This confirms the failure modes on a new application store.

## Boundaries and tests

- Text profiles require a complete eligible column and evidence from both
  its name and its values. A text format cannot establish a currency,
  sales policy or conversion factor. The check emits no example values.
  [Tests](../../../../dev_tools/tests/test_documentation_quantities.py)
  vary labels, support, consent, storage classes and exceptional values.
- The [scope tests](../../../../dev_tools/tests/test_documentation_grounding.py)
  distinguish qualifiers present in an identifier from unverified
  specializations. These English-language checks cover selected patterns.
  They cannot prove that every possible phrasing is safe.
- [Role tests](../../../../dev_tools/tests/test_documentation_roles.py)
  cover incomplete and repeated pairs, unsafe names, shared parent
  attributes and missing participation. [Review tests](../../../../dev_tools/tests/test_documentation_review.py)
  cover negative, malformed and unavailable votes and budget exhaustion.
- The [view tests](../../../../dev_tools/tests/test_view_descriptions.py)
  use synthetic joins, aliases, expressions, hidden inputs, unions and
  restarted runs. A definition carried from a field remains an inference.
  A source edit, rejection or restoration invalidates a pending copy,
  including when the caller submits an old approval directly. An owner
  who already approved a view independently can still restore it.
- Three counterexamples refined the candidate. An uncommon weight can
  coexist with mostly monetary amounts. The text check requires support
  across rows and distinct values and excludes competing formats. A
  multi-field parent can have distinct attributes without being a
  classification table. Only a key and a single descriptor qualify for
  that suggestion. Finally, a SQLite join between an integer and a text
  key can match several spellings of the integer. The reviewer receives
  evidence about joined key columns without a uniqueness guarantee.
- A subsequent diagnostic found that 77 records shared just 49 pairs
  of related parents. Repeated pairs rule out treating the pair as the
  record identity. The two fully matched references still support an
  association for a record with its own attributes. The revised fallback
  preserves those associations and differentiates a simple lookup from
  a parent grouping many children. Bare table labels trigger another
  review when a checked alternative is available. Wide tables keep
  supporting fields in the same bounded batch as the row definition.
- A grouping column can retain its source value while its definition
  no longer fits the row. The source referred to the order for a single
  line item. The subtotal describes a group of lines. Propagation stops
  at grouping, aggregation and duplicate elimination, including through
  a nested view. Grouping keys now describe how the inputs are grouped.
  A separate check challenges a qualified name that was reduced to the
  name of the record, obscuring the distinction between an organization
  and its contact.
- All 809 supplied shipment dates and all 830 values in each of the
  order and required date fields had a midnight clock component. The
  declarations and storage representation allow timestamps. There is
  no evidence of the actual hour of dispatch. The profiler marks
  calendar precision when observed ISO dates have no time beyond
  midnight. A nonzero clock component, including fractional seconds,
  prevents that inference. The review checks apply to draft and revised
  text before propagating the interpretation to a view.
- The direction of units on order remains an owner decision when the
  source cannot distinguish supply from demand. The scoring rubric still
  counts an unresolved definition as a miss.

All fixture checks and expected counts remain outside the package.
The dictionary revision changed from `dictionary-8` to `dictionary-12`.
This comparison uses new stores and does not change prior owner decisions.
