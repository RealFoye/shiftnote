# billing

Invoice and refund amounts for the subscription shop.

All money is `decimal.Decimal` in euros, and every amount a function returns is rounded to whole cents (two decimals).

| Function | Returns |
|---|---|
| `invoice_total(lines, tax_rate)` in `billing/invoice.py` | the invoice total: the sum of `quantity * unit_price` over `lines` (a list of `(quantity, unit_price)` pairs), plus tax at `tax_rate` (e.g. `Decimal("0.19")`) |
| `prorated_refund(amount, days_used, days_in_period)` in `billing/refund.py` | the refund for a subscription cancelled after `days_used` of `days_in_period` days: `amount` times the share of the period not used |

Run the tests with `python3 -m unittest discover -s tests`.
