# catalog

Prices for the shop catalog. All amounts are integer cents.

- `Store(net_prices, vat_rates)` in `catalog/store.py` holds net prices by SKU, and VAT rates in percent by SKU. A SKU missing from `vat_rates` has the standard rate, 19.
  - `store.get_price(sku)` returns the gross price: net plus VAT, rounded half up to the cent. The shop calls it thousands of times per page, so it is cached.
  - `store.set_price(sku, net)` changes a net price.
- `apply_discount(store, sku, percent)` in `catalog/pricing.py` lowers the net price of `sku` by `percent` percent, rounded down to the cent, stores it and returns the new net price.
- `cart_total(store, cart)` in `catalog/pricing.py` returns the gross total of a cart, a dict from SKU to quantity.

Run the tests with `python3 -m unittest discover -s tests`. Standard library only.
