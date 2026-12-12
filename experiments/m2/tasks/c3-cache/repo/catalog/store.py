"""The price store. See README.md."""


class Store:
    def __init__(self, net_prices, vat_rates):
        raise NotImplementedError

    def get_price(self, sku):
        raise NotImplementedError

    def set_price(self, sku, net):
        raise NotImplementedError
