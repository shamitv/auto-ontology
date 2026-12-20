<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Why a glossary calculation and two business roles lost detail

[Previous observations](../follow-up/results.md) · [Scoring protocol](../benchmark.md)

## A correct expression sometimes failed the second review

The prior Northwind run retained the field definition for
`Order Details Extended.ExtendedPrice`. The linked glossary reviewer
declined its interpretation while accepting the five other drafts in
the same response. No timeout, missing answer or budget failure would
leave those five votes intact. The reviewer returns booleans, so we
cannot infer its reasoning from this response.

Two earlier runs had the same six draft definitions, paths, roles, units,
warnings and operations. Reconstructing the review input from each
capture revealed two problems.

1. New catalogs assign fresh IDs. Sorting by those IDs placed the
   calculation last in the unsuccessful review and first in a successful
   one. Sorting the six items for comparison yielded matching hashes.
2. The reviewer saw a definition containing arithmetic and a broad price
   label. It lacked a separately resolved expression against which to
   check the arithmetic. It also lacked the join and the scope of the
   fractional input. A table can supply a join without contributing an
   operand.

[Glossary review](../../../../py_ontology/documentation/concept_review.py)
now orders drafts by physical schema, table and column before batching.
The anchor stays first and other paths have a stable order. A resolved
view supplies its checked grain and join context once per batch. A
resolved field supplies its rendered expression and the units of its
verified inputs. An input fraction does not assign a unit to the output.
The packet excludes private IDs, source values and raw SQL.

The review checkpoint covers the ordered packet, including these facts.
Changing the operand scale invalidates the old votes. Rejected, malformed
and over-budget reviews still leave the affected proposals unresolved.
Run usage distinguishes explicit negative votes from unavailable
responses and budget gaps. The [regression tests](../../../../dev_tools/tests/test_linked_concepts.py)
exercise changed order, changed evidence, withheld votes, errors and
resumption.

### Separate position experiment

Using the earlier failed batch, remove only the warning added **after**
the vote. Keep the five siblings in their original relative order and
insert the same calculation into each of six positions. Compare the old
and new review instructions and evidence at each position. Use Qwen at
temperature zero with reasoning disabled and the same six-boolean output
schema. Visit positions 6, 1, 4, 2, 5, 3, alternating which version goes
first. There is one request per cell. No decisions are saved to a catalog.

| Review input | First | Second | Third | Fourth | Fifth | Sixth |
| --- | --- | --- | --- | --- | --- | --- |
| Previous | Accept | Accept | Accept | Accept | Decline | Decline |
| Revised | Accept | Accept | Accept | Accept | Accept | Accept |

All five siblings passed every time. The revised code chooses the third
position for this schema, with identical input for the two earlier runs
whose drafts matched. The experiment reproduces sensitivity to position
and tests the revised evidence and instructions together. It cannot
attribute the gain to one prompt sentence or establish a general error
rate. These 12 calls are separate from the fresh database comparisons.

## How a relationship became a grouping label

The previous [table guidance](../../../../py_ontology/documentation/roles.py)
preferred a checked base relationship when competing view projections
existed. That choice was useful for categories. However, the text
suggested that any parent with multiple children grouped those children.
The same generic text could return on a retry. The validator also
allowed a repeated table label when a second clause restated the row
grain.

- **Shippers.** The previous wheel produced “One shipper grouping related
  order records.” All 830 order references resolve to three carriers.
  The reference name `ShipVia` and the company field give the author
  better clues to the service than the count of orders.
- **Customer.** All 59 customers have both an incoming invoice relationship
  and a support representative reference to an employee. The previous
  wheel accepted “A customer record in the database, each row representing
  one customer.” Its fallback could also reduce the customer to a group of
  invoices. Both descriptions omit the customer's role.

A distinctive reference name now prompts the author to explain the role
and cite a checked link. This applies to an unambiguous base record with
one incoming relationship and at most one outgoing relationship.
The checks require complete observed matches. They exclude view-only paths,
self-links, bridges, ambiguous paths and partial coverage. Ordinary
classification and grouping remain available. A matching identifier alone
does not supply a named business role.

[Draft and review](../../../../py_ontology/documentation/review.py) share
the supporting link IDs. Local checks reject repeated grain clauses when
a stronger role is available. For the named roles they also reject empty
grouping language and missing direct citations. A disputed role gets a
bounded redraft and another review. No rule asserts a service occurred
or makes participation mandatory. [Synthetic inspection records](../../../../dev_tools/tests/test_documentation_roles.py)
test both directions, misleading views and incomplete evidence.

For this comparison we score the two table descriptions separately from
the frozen lists. A shipper must provide transport or delivery for orders.
A customer must have a meaningful role such as buying, being billed or
receiving support. Repeating the name or grouping records is insufficient.
The existing category and credit checks remain separate as well.

## A second error appeared in the intermediate build

The [four intermediate captures](intermediate.csv) used revision
`ae661f8b733cc7d0e6f84059f9a1428016c4c775`, wheel SHA-256
`4953f64a462c401852d0aed69961677d1d98da8513e252595d82921bf8b64fba`.
Both repetitions passed every required glossary role. Both table
descriptions passed once and failed once. The initial author request
for each table had the same hash across repetitions.

The second Customer draft said that a customer “places invoices.”
The invoice reference does not identify the person who issues an
invoice. The second Shippers draft described orders “placed by
employees.” Nothing in the cited carrier relationship establishes
that. Qwen accepted both drafts. The earlier check required a real link
but allowed a sentence to introduce another participant or action.

The next build limited role evidence to distinctive reference names.
It asks who fills the role on an outgoing reference or what function
the target serves on an incoming one. The [local validator](../../../../py_ontology/documentation/grounding.py)
checks the citation, other relationships and explicit passive actor
phrases. It applies to reviewer changes as well as drafts. This check
covers common wording and can miss paraphrases. The ordinary links
remain available for field descriptions and the relationship graph.

Another intermediate result lost the geographic context of
`Customers.Region` once. The first author request was identical to
the first control's. The reviewer shortened the wording to “Region of
the customer.” This is a separate field, outside the named role path.
It received no credit in the first intermediate run.

## A disputed role still needed a better alternative

The [second build](second-build.csv) used revision
`e19cead5455f536b83cf947544775a35063112d6`, wheel SHA-256
`027763d19dda3b855f8e39c7a85227e0472d2f323589aa0f6384d8512fcac1c4`.
Across all six runs the required glossary roles passed. Both table
descriptions passed twice in three attempts. Neither unsupported action
recurred. Two gaps remained.

- **Outgoing reference.** One Customer description was withheld. The
  first draft failed local checks. The redraft and reviewer correction
  still described join mechanics. The earlier change had removed the
  generic grouping alternative, leaving no local wording for this case.
  When exactly one named role is on a checked local key, a disputed
  draft can now use a short assignment phrase based on that key's name.
  This alternative must pass the same evidence checks and an independent
  review. A partial match, unsuitable key name or negative vote cannot
  authorize the wording.
- **Incoming reference.** One Shippers definition explained only the
  reference through a particular field. The revised instructions ask
  what function the target serves. The local check flags a reference
  path presented as the function. A reader should understand the purpose
  without looking up another field.

Two focused author and review trials per table used reconstructed
evidence from the public sources. The carrier role explained delivery
in both trials. In both customer trials the first draft failed and an
independent vote accepted the local assignment. These diagnostic trials
do not contribute to the before-and-after scores.
