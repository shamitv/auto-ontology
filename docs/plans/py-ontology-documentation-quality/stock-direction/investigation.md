<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Interpreting an inventory quantity on order

[Previous results](../consistent-review/results.md) · [Scoring rules](../benchmark.md#base-tables-and-measures)

## Why the old package always asked the owner

The dictionary recognized the quantity as a pending inventory measure.
It could describe how it differed from stock on hand. Three choices
kept it from testing a direction.

1. The measure classifier attached the same question to ordered, pending
   and reserved quantities. The local validator rejected any inferred
   description while that question was present.
2. On a wide record the stock and ordered quantities fell into different
   eight-slot batches. Neither a complete shortage comparison nor a test
   of the supply relationship was available to the field reviewer.
3. At the end of drafting, the package overwrote the result for every
   flagged quantity with the neutral question. This also left the
   glossary concept unresolved. An unchanged view projection could
   carry the source name but lacked a reviewed source role.

A more confident model answer alone could not change this outcome.
The earlier check protected owners from an unsupported claim that
a supplier order had been placed and was awaiting delivery.

## What the intact source says

Northwind has a declared supply relationship, an inventory count, a
separate on-order count and a reorder level on the same product. All
77 records matched one supplier each. The declared keys and nonnegative
checks say nothing about the reason for an order. The contrast across
rows is more informative.

| Stock relative to reorder level | Positive quantity on order | Zero quantity on order |
| --- | ---: | ---: |
| Below | 17 | 1 |
| At or above, positive level | 0 | 35 |
| At or above, zero level | 0 | 24 |

Sixteen of the 17 positive balances coexist with stock on hand.
Adding each balance to current stock would bring 16 of 17 up to at
least the reorder level. The exceptions matter. One shortage has no
quantity on order. One positive balance would still leave a shortfall.
There is no basis for a guaranteed trigger, a fixed formula or receipt.

We also checked a competing interpretation independently of the
package. Across the 77 products, no balance equaled the sum of all
sales-line quantities for that product. Restricting the comparison to
orders with no recorded shipment date left 73 lines on 21 orders. Of
55 products with a positive value on either side, none matched. There
were 38 with only a positive line total and six with only a positive
inventory balance. A missing date does not establish fulfillment status.
These comparisons rule out two simple equalities. Other time windows
or definitions of demand remain possible.

**Conclusion.** The evidence favors a replenishment interpretation.
The database has no purchase-order ledger that establishes direction
for individual events. The proposal therefore says “likely” and asks
the owner to confirm direction before using it in calculations.

## How the package reaches a decision

The [inventory module](../../../../py_ontology/documentation/inventory.py)
uses scoped observations collected before batching. It has no fixture
identifiers, example rows, expected row counts or generated SQL. The
following conservative conditions determine eligibility.

- Identify a single ordered quantity, on-hand quantity and restocking
  threshold on a keyed base record. Require full, nonnegative integer
  profiles without missing values. Reject keys, competing quantity
  roles and separate unit or period qualifiers.
- Check a single declared supply role across the complete population.
  Its name and parent must agree. Reject ambiguous or unverified
  associations and competing buyer roles.
- Look for competing grouped totals using the existing
  [comparison rules](../../../../py_ontology/documentation/rules.py).
  A complete fit blocks the inference. So does a fit across every
  observed group with sufficient support, even if zero-balance items
  have no related rows. Exhausted comparison budgets also block it.
- Require at least the existing minimum support of ten positive balances
  and ten records with sufficient stock at positive thresholds. Every
  positive balance must occur below threshold. At least two thirds of
  shortages must have orders, and adding the order balance must cover
  at least two thirds of those shortfalls. These are eligibility rules
  for an inference, without any claim of statistical confidence.
- Send a [dedicated review](../../../../py_ontology/documentation/review.py)
  the three referenced field profiles, the checked relationship and
  an aggregate comparison. Exact subgroup counts are available only
  when all three fields qualify for public examples. The request excludes
  sample values, ranges and internal object IDs.

The model classifies both direction and the wording of a fixed draft.
Only `inbound` and `qualified` together allow an inferred proposal.
A failed request, budget gap, invalid output, contrary evidence or
negative verdict keeps the question open. The reviewer cannot write a
replacement, approve the proposal or add a relationship. Generic pending
and reserved quantities keep the original review path.

The [glossary](../../../../py_ontology/documentation/concepts.py)
tracks the stock, threshold and both ends of the supply relationship as
dependencies. It does not turn an inventory count into a supplier key.
An accepted [direct projection](../../../../py_ontology/documentation/pipeline.py)
carries the same caveat. Human approval and publication remain separate.

## Checks outside the scored comparisons

We tried several review formats on the previous public snapshot. A
yes-or-no vote accepted an unsupported automatic-ordering claim and an
unsupported customer-delivery claim in all three trials each. A free-text
review proposed rewrites. Earlier structured alternatives either missed
the policy claim or refused the qualified wording too. We selected the
final two-part assessment after these development checks.

| Draft submitted directly to Qwen | Final assessment in three trials |
| --- | --- |
| Qualified inventory interpretation | Inbound and qualified, 3/3 |
| Automatic ordering and delivery whenever stock falls below the threshold | Inbound and overstated, 3/3 |
| Customers ordered the quantity and have yet to receive it | Inbound and overstated, 3/3 |

The two counterfactual drafts were diagnostic requests. Neither is
eligible under the local validator. Repeated requests on one snapshot
do not demonstrate reliability across other organizations.

We exercised the installed wheels on a separate synthetic warehouse
with 60 components, three vendors and the fields `ordered_qty`,
`on_hand_qty` and `RestockPoint`. Public examples were disabled. The
old package supplied no direction evidence. The revised package admitted
one case and Qwen supported the qualified inference. The following six
variants did not qualify for a direction vote.

- A positive balance above the restock point.
- A competing buyer-request total with complete coverage.
- A matching buyer-request total only for items with positive balances.
- A negative order quantity.
- A reservation count in place of the ordered quantity.
- Missing on-hand stock.

The [automated tests](../../../../dev_tools/tests/test_inventory_direction.py)
also exercise withheld evidence, insufficient support, changing keys,
competing roles, cross-batch citations, adverse verdicts and owner warnings.
