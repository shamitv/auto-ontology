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
