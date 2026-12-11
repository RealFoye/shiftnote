# ordersync

Parses the nightly order and refund exports from the shop and reconciles them.

| Function | Returns |
|---|---|
| `parse_orders(path)` in `ordersync/orders.py` | a list of `Order` records, one per order line, in file order |
| `parse_refunds(path)` in `ordersync/refunds.py` | a list of `Refund` records, one per refund line, in file order |
| `net_revenue(orders, refunds)` in `ordersync/refunds.py` | the total of all orders minus the total of all refunds, in cents; refunds for order ids that aren't in `orders` are ignored |

`Order` and `Refund` are defined in `ordersync/models.py`.

## Export format

One record per line, fields separated by `|`. Surrounding spaces in a field are ignored. Lines starting with `#` are comments, and blank lines are skipped. Amounts are in euros with exactly two decimals (`12.50`, `0.29`) and must be converted to whole cents without any loss.

- Orders: `order_id|customer|amount`
- Refunds: `order_id|amount|reason`

## Tests

Run the tests with `make test`.
