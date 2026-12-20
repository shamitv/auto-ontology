<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Why the shipping name lost its meaning

In the [preceding comparison](../stock-direction/results.md), one of
three revised runs defined `Orders.ShipName` as “Name under which the
shipment was sent.” This leaves the reader guessing whether the name
belongs to the sender or recipient. Two direct projections inherited
the same ambiguity in `Invoices` and `Orders Qry`.

## Where the wording entered

We reconstructed the author request using the installed control package,
its scoped catalog and the original source snapshot. The batch containing
the name had the same message SHA-256 across all six previous captures,
`136c5a3786f2b7131f800f8e757bf6889668c4326e239c538fa3ffebfe1a4d51`.
The following review requests differed. Replaying the one-field retry
for the street address reproduced the logged request hashes for that
retry and its review. The name had no suggestion, appended observation
or retry. The persisted proposal has an empty issue. A reviewer rewrite
would have required a nonempty issue. Together these observations locate
the error in the initial draft and its acceptance.

The old [name check](../../../../py_ontology/documentation/roles.py)
stops a qualified field from becoming just the name of its record.
“Shipment” and “sent” gave the draft enough additional content to pass.
The [address logic](../../../../py_ontology/documentation/addresses.py)
used matching companion names only for geographic subdivisions. Neither
check asked which party the name identified. The views faithfully carried
the accepted source meaning. Fixing their lineage would leave the error
in the dictionary.

## What supports the role

The shipping name sits with a shipping address, city, region, postal code
and country. The invoice view separately exposes the customer company,
shipping name and carrier. Joining the 830 orders through the declared
customer and carrier keys gives these counts.

| Comparison against the populated shipping name | Matches |
| --- | ---: |
| Customer company | 744 |
| Customer contact | 0 |
| Carrier company | 0 |

Trimming and folding case still leaves 86 differences from the customer
company. In 77 of those, all five address components match the customer
address when two missing components count as equal. Even matching
addresses do not establish that two names are interchangeable.

The defensible inference is the name of the recipient at the delivery
address. The evidence does not establish a person, company, registered
name, contractual buyer or actual receipt. These joins and counts are
diagnostics for the benchmark only.

## Package changes

The [address pass](../../../../py_ontology/documentation/addresses.py)
groups fields before the dictionary splits a wide table into batches.
A recipient inference requires a delivery qualifier shared by one name,
a locality, a country and a street or postal field. It accepts forms such
as `deliver_to_name` and `ShippingName`. A billing group or a city from
a different group cannot supply the missing context.

The name must have a complete, populated text profile. Keys, restricted
names, ambiguous candidates, mixed storage, views and competing roles
are excluded. The pass screens for vessel identifiers and carrier records.
The role carries three scoped field names. It copies no companion values
and works with examples disabled. There are no dataset names, expected
counts, sample values or query templates in the rule.

The [draft and review checks](../../../../py_ontology/documentation/review.py)
apply the same test to an inference at either stage. A short phrase must
identify whose name it is. The check recognizes recipient, addressee,
consignee and receiving party, including possessive forms. Mentioning
the recipient in a sentence about a carrier is insufficient. A conflicting
draft can receive a supported revision. A failed check on the final
wording triggers the existing bounded correction path. The suggested
replacement still needs a fresh verdict. A veto can leave the proposal
withheld. No proposal is automatically published.

The English phrasing check deliberately covers a small set of forms.
An accurate, unusual paraphrase may require a second review. An omitted
or conflicting address group leaves the field on the ordinary review
path. The rule cannot establish the identity of the party or interpret
arbitrary masked names.

## Controlled tests outside the scored runs

We applied each installed wheel's local validator to the same complete
field profile. The [earlier comparison](../stock-direction/results.md)
and preceding reports contain 36 reviewed instances of this name, with
three distinct phrasings. Repetitions are useful for checking compatibility
but do not represent independent examples.

| Test input | Old validator | New validator |
| --- | ---: | ---: |
| Recipient at the shipping destination | Accepted 26/26 | Accepted 26/26 |
| Recipient at the shipping address | Accepted 9/9 | Accepted 9/9 |
| Ambiguous “under which” wording | Accepted 1/1 | Blocked 1/1 |
| Unsupported company, sender, carrier or completed receipt | Accepted 4/4 | Blocked 4/4 |
| “Intended addressee’s name.” | Accepted | Accepted |

We then injected the exact ambiguous draft and an accepting first verdict
into each wheel. This isolates what happens when the reviewer misses the
problem. We used only the relevant field profile, the table summary and
any companion labels, without examples. The second fixture was a synthetic
20-row parcel table with `deliver_to_name` separated from the locality,
country code and postcode by nine unrelated fields.

In three replays per fixture the old package retained the injected text
all six times. The revised package blocked it in all six and submitted
“Name of the recipient at the delivery address.” for a new independent
yes-or-no decision. Qwen verified it six times. Only the final votes in
this diagnostic were live model calls. The [automated tests](../../../../dev_tools/tests/test_documentation_addresses.py)
also exercise an incorrect reviewer rewrite, a negative final vote,
insufficient evidence and a geographic subdivision in the same address.

## The adjacent address failure in the intermediate wheel

We ran one fresh pair against intermediate build `1ff13df0`. Chinook
passed 23/23 reviewed definition checks. Northwind passed 22/23 and
102/102 view field descriptions. The recipient and both projections
were clear, but `Orders.ShipAddress` was withheld. Its last proposed
wording still added an address subtype absent from the restricted
identifier. We stopped that build after this pair and retained the
outcome here. It is separate from the three final comparisons.

The original [restricted-field retry](../../../../py_ontology/documentation/roles.py)
could simplify an unqualified address, but it had no equivalent for a
qualified destination. After a dispute the model could again supply
an unsupported subtype. The final package gives a restricted address
in an eligible recipient group the matching field names as context.
If its first review fails, a local alternative preserves the delivery
role without specifying an address subtype. It still requires a fresh
verdict. A postal code, address from another group or field with no
matching recipient evidence does not receive this alternative.

We reran the six recipient replays on the final package with the same
outcome. Three further tests injected an unsupported residential, home
or street address and an accepting reviewer. All three failed the
local check. Qwen verified “Delivery address for this order.” on each
new vote. None of these tests required reading a restricted value.
