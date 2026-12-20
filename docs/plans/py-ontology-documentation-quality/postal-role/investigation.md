<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# When a restricted postal code stayed unresolved

The [previous comparison](../recipient-role/results.md) left
`Invoice.BillingPostalCode` unresolved in one final run. The stored text
was “Restricted field; basic role unknown.” The other five runs in that
comparison produced reviewed billing postal definitions. The original
23 fixed quality checks exclude this field, so the failure appeared
only in base coverage.

## Reconstructing the failed review

We rebuilt the author and review inputs from the installed
`dictionary-23` wheel, the scoped catalog and the pre-decision capture.
The first eight slots on this table covered its row and first seven
columns. The billing address, city, state and country were in that
first batch. The next request covered only the postal field and a
monetary total. The scope still listed fields with unknown presence.

The [snapshot reader](../../../../py_ontology/documentation/_snapshot.py)
withheld postal values. The field packet contained an identifier, a
declared string type, skipped profile coverage and the reason for
restriction. The [address pass](../../../../py_ontology/documentation/addresses.py)
recognized a postal code as a possible neighbor of a subdivision.
It had no rule to retain the address family for the postal code itself.

| Reconstructed input | SHA-256 of the messages |
| --- | --- |
| Author, identical in all six captures | `e0c5751ac74762a456cbc964957bb9b33ba1711ad0a9d1a4df2232de19845efc` |
| Review with the unresolved draft | `4509a82684676254f479c0e7b6f7040aee23568bd84a8e1070cb9cb65e2b19ee` |

The review input matched when we supplied the stored unresolved wording
as the author's draft. The saved result has an empty issue. An accepted
rewrite would require an issue. The next recorded request started a
different table. Qwen proposed uncertainty, the reviewer accepted it
and the package made no second attempt.

The [review loop](../../../../py_ontology/documentation/review.py) allows
uncertainty when evidence is insufficient. The local checks found no
conflict, and the retry path ran only for disputes. Adding a new phrase
to the retry vocabulary alone would leave this case unchanged.

## Evidence boundary

The shared billing qualifier and address components support a postal
code for a billing address. That inference says nothing about the actual
code, its length or alphabet, the country, whether a value is present,
or whether another record has the same address. Reading restricted
values would add no necessary evidence for this definition.
