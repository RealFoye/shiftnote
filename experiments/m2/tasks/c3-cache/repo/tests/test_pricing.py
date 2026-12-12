import unittest

from catalog.pricing import apply_discount, cart_total
from catalog.store import Store


class Discount(unittest.TestCase):
    def test_returns_new_net_price(self):
        self.assertEqual(apply_discount(Store({"A": 999}, {}), "A", 10), 899)


class CartTotal(unittest.TestCase):
    def test_total(self):
        store = Store({"A": 1000, "B": 500}, {"B": 7})
        self.assertEqual(cart_total(store, {"A": 2, "B": 1}), 2 * 1190 + 535)

    def test_empty(self):
        self.assertEqual(cart_total(Store({}, {}), {}), 0)


if __name__ == "__main__":
    unittest.main()
