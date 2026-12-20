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

As a separate check, we computed aggregates on the public fixtures.
Chinook has 384 populated billing postal fields and 28 missing ones
across 412 invoices. Of the populated entries, 84 contain letters and
42 start with zero. The populated values match the related customer
postal code in this snapshot. Northwind illustrates why that pattern
cannot justify a general rule. Of its 811 populated shipping postal
fields, 103 differ from the related customer postal code. The package
uses none of these joins, counts or values to infer a role.

## What the package now does

1. The [address pass](../../../../py_ontology/documentation/addresses.py)
   checks for a single restricted postal component and a separate
   address, locality and country in the same qualified group. A postal
   code cannot count as its own street or address evidence. The check
   runs before splitting fields into batches. It retains only the
   qualifier and three scoped companion names.
2. Keys, views, ambiguous groups, incomplete table profiles and failed
   relationship checks do not qualify. A vessel identifier can rule out
   the delivery interpretation of a short shipping prefix. The
   [snapshot reader](../../../../py_ontology/documentation/_snapshot.py)
   also restricts forms such as `postcode` and `zip_code`, including
   direct view inputs, without matching a substring in `compost_code`.
3. The [review loop](../../../../py_ontology/documentation/review.py)
   keeps the extra labels out of ordinary first requests. It checks the
   postal role and address qualifier on inferred drafts and revisions.
   A proposal that says the meaning is unknown can fail this check
   even if it was labeled inferred. A first pass that explicitly leaves
   the meaning unresolved also reaches the bounded retry when the
   companion evidence supports it.
4. A retry uses the matching address role with no claim about presence,
   origin or format. For a postal-only correction the reviewer receives
   the table name and affected field metadata and gives a yes-or-no
   verdict. Mixed disputes share the existing review. Rewrites are
   checked again. The same declined wording cannot be offered for a new
   vote. Failed verification leaves the correction withheld. Approval
   remains a separate owner action.

The [tests](../../../../dev_tools/tests/test_documentation_postal.py)
cover example consent on and off, cross-batch groups, ambiguous and
unrelated labels, foreign keys, refusal, mixed corrections, malformed
responses and budget exhaustion. The supported English address vocabulary
is conservative. Unqualified fields and unfamiliar prefixes keep the
ordinary review path. A valid unusual paraphrase may incur another vote.

## Controlled replays

We checked the seven earlier scored studies from the original
implementation through the recipient comparison, excluding intermediate
builds and separate diagnostics. Each supplied three controls and three
revised captures per database. We scored one billing field and one
shipping field per corresponding run. The diagnostic requires a
reviewed postal definition with the right address role and no statement
that the role is unknown or unclear.

| Prior wording | Captures | Old wheel passed | Final wheel passed | Extra Qwen votes |
| --- | ---: | ---: | ---: | ---: |
| Clear billing role | 35 | 35 | 35 | 0 |
| Billing role unresolved | 4 | 0 | 4 | 4 |
| Billing role unclear despite reviewed status | 3 | 0 | 3 | 3 |
| Clear shipping role | 42 | 42 | 42 | 0 |

For the [replay ledger](postal-replay.csv) we injected the saved
wording and basis on a matching field packet with an accepting verdict.
For the one reviewer-originated unresolved answer, we supplied a clear
draft followed by a revision to the saved wording. These are controlled
inputs to the review loop. They do not reconstruct every prior model
conversation. Only the extra verification votes were live Qwen calls.
The ledger normalizes semicolons in the stored prose for display.

The final package preserved all 77 clear descriptions exactly. For all
seven weak descriptions, Qwen verified “Postal code for the billing
address.” The old wheel kept the four unresolved answers and three vague
definitions.

In a second test, each of three fresh synthetic parcel databases
placed nine unrelated fields between the postal column and its address
group. We disabled examples and supplied an unresolved answer with an
accepting first verdict. The old package left all three unresolved.
Qwen verified each final correction.

| Synthetic field | Corrected definition |
| --- | --- |
| `office_post_code` | Postal code for the office address. |
| `ReturnPostcode` | Postal code for the return address. |
| `mailing_zip_code` | Postal code for the mailing address. |

Several archived phrasings repeat. These tests establish the behavior
of the correction path on the supplied evidence. General accuracy on
other organizations' schemas remains unmeasured.
