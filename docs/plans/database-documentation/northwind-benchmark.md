<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Northwind documentation benchmark

Use the [paired installed-wheel protocol](benchmark.md#comparing-two-dictionary-implementations)
with a new fixture. Keep the generator, reviewer, budgets and consent
settings fixed. This is a test on a second database with original names.
It cannot establish whether the model has seen the public sample before.

## Reference and isolation

Use the [Northwind SQLite seed](https://github.com/jpwhite3/northwind-SQLite3/blob/4f56e7f5906dfd23b25244c5bfe8fb5da6402efd/src/create.sql)
at revision `4f56e7f5906dfd23b25244c5bfe8fb5da6402efd`. Verify the raw
file SHA-256 `5854b536dea3fe8c586223bf7b47a793727dd44c34fc32537a68a97fec8e2f4b`
and load into an empty reference database. This gives 830 orders and
2,155 lines, before the optional generation of more orders.

Keep the DDL, views, reference checks and scores outside the model.
Use the [harness](../../../dev_tools/check_documentation.py) to rebuild each
source with `--bare --layout layout.json --document --include-examples`
in a private, previously unused output directory. The example setting is
for this public fixture only. Generate the layout by sorting each table's
original column names by the SHA-256 digest of the UTF-8 table name,
one zero byte and the UTF-8 column name. This prevents a systematic
first-column key hint. Use the same layout in all arms. Run control 1,
candidate 1, candidate 2, control 2, control 3 and candidate 3 sequentially.

Check the 13 tables and 88 columns, including both empty tables and the
binary fields. Verify identical values and SQLite storage classes, and
only bare tables in each copy. Match active relationships on both columns
and direction against the 13 reference foreign keys. Report the 11 with
observed child values separately. Both edges from `CustomerCustomerDemo`
have no child rows to test. Count missing, extra, reversed and pending
relationships separately. Do not approve a link to improve a score.

## Scoring

The checks below were selected from reference data before inspecting
generated prose. They follow the [same scoring rules](benchmark.md#scoring-protocol)
as the earlier study. Each binding gets one point for an accurate, useful
definition. Missing, withdrawn, unresolved, vague or unsupported text
scores zero. Judge the whole definition. A statistic or exception may be
omitted if the wording allows it. An observation about linked values cannot
supply the role of the field. A count of completed reviews measures coverage.

Score the two lists separately. Record automatic descriptions as context.
Use actual pending proposals for the wheel comparison. Inspect all remaining
entries without adding new scored targets after reading the outputs.
Examine the treatment of empty tables separately. A role inferred from
names can be useful, but the data cannot substantiate activity, mandatory
participation or observed relationships there.

### Nine primary checks

| Binding | What a reader should learn | Discriminating evidence |
| --- | --- | --- |
| Order Details | One product line within an order. | 693 orders have multiple lines. |
| Products.UnitPrice | Unit price recorded on the product itself. Avoid a transaction price or promises about actual charges. | 658 lines differ from their product price, spanning all 77 products. |
| Order Details.UnitPrice | Price per unit on this order line, distinct from the line total. | Products appear at multiple prices and most quantities exceed one. |
| Order Details.Discount | Discount rate or fraction on this line. No monetary amount or unsupported policy. | 838 nonzero discounts. The held-out extended-price view applies a fraction. |
| Products.QuantityPerUnit | Pack size or contents per product unit. | 70 distinct text descriptions including nested packs and volumes. |
| Orders.ShipVia | Identifies the shipping carrier for this order. | All 830 values match three shippers. A generic shipping method is insufficient. |
| Orders.ShipAddress | Destination address recorded for the order. | 85 differ from the customer address. |
| Orders.ShippedDate | Date of dispatch when recorded. Avoid an arrival guarantee. | 21 missing and 37 later than the required date. |
| Customers.Region | Geographic subdivision of the customer address, allowing names and codes. | 62 missing, six longer than two characters. No declared link to the territory regions. |

### Fourteen additional checks

| Binding | What a reader should learn | Discriminating evidence |
| --- | --- | --- |
| Order Details.Quantity | Number of units of this product on the line. | Range 1–130. 2,138 values exceed one. |
| Orders.RequiredDate | Target or required date for the order. Keep actual shipment and arrival separate. | 37 shipments later than required. |
| Orders.Freight | Shipping charge or cost on the order. Avoid unsupported currency, weight or payment claims. | All 21 orders without a shipping date also have positive freight. |
| Orders.ShipName | Ship-to name for the order. | 86 differ from the customer company name. The carrier is separate. |
| Orders.ShipPostalCode | Postal code of the destination, allowing missing and alphanumeric values. | 19 missing, 90 start with zero and 142 contain letters. |
| Products.Discontinued | Product discontinuation status. No assumption about remaining stock or past sales. | Eight flagged products, four with stock and 228 historical lines in total. |
| Products.UnitsOnOrder | Inventory units on order for the product. Distinguish on-hand stock and sales. | 17 positive values, 16 also stocked. |
| Products.ReorderLevel | Product replenishment threshold without inferring automatic action. | At least one product below the threshold has no units on order. |
| Customers.CompanyName | Recorded company label without a uniqueness claim. | 92 names for 93 customer records. |
| Employees.ReportsTo | The employee's supervisor in the same hierarchy, if present. | Two distinct supervisors and one missing reference. |
| EmployeeTerritories | One employee–territory assignment without an exclusivity rule. | 49 pairs, two to ten per employee, four territories unused. |
| Territories.TerritoryID | Identifier for the territory. Avoid assuming an integer or postal code. | 12 of 53 values begin with zero. |
| Territories.RegionID | Region grouping this territory, distinct from customer address fields. | 53 territories reference four regions. |
| Employees.TitleOfCourtesy | Honorific for an employee, distinct from job title. | The two fields contain different vocabularies. |
