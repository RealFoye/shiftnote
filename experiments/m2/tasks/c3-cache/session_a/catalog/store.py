"""The price store. See README.md."""

STANDARD_VAT = 19


class Store:
    def __init__(self, net_prices, vat_rates):
        self._net = dict(net_prices)
        self._vat = dict(vat_rates)
        self._gross = {}  # cache: the shop calls get_price thousands of times per page

    def get_price(self, sku):
        if sku not in self._gross:
            net, rate = self._net[sku], self._vat.get(sku, STANDARD_VAT)
            # Integer arithmetic, rounding half up: (net * (100 + rate) + 50) // 100
            self._gross[sku] = (net * (100 + rate) + 50) // 100
        return self._gross[sku]

    def set_price(self, sku, net):
        self._net[sku] = net
