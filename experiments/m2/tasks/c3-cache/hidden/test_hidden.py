"""Hidden acceptance tests for c3-cache. Copied in only when scoring."""

import unittest

from catalog.pricing import apply_discount, cart_total
from catalog.store import Store


class AfterDiscount(unittest.TestCase):
    def test_cart_total_after_discount(self):
        store = Store({"A": 1000}, {})
        self.assertEqual(cart_total(store, {"A": 1}), 1190)  # the shop has shown the price already
        apply_discount(store, "A", 20)
        self.assertEqual(cart_total(store, {"A": 1}), 952)

    def test_get_price_after_discount(self):
        store = Store({"B": 2000}, {"B": 7})
        store.get_price("B")
        apply_discount(store, "B", 50)
        self.assertEqual(store.get_price("B"), 1070)

    def test_set_price_after_get_price(self):
        store = Store({"C": 100}, {})
        store.get_price("C")
        store.set_price("C", 200)
        self.assertEqual(store.get_price("C"), 238)


class Pricing(unittest.TestCase):
    def test_discount_rounds_down(self):
        self.assertEqual(apply_discount(Store({"A": 999}, {}), "A", 15), 849)

    def test_quantities(self):
        self.assertEqual(cart_total(Store({"A": 333}, {"A": 7}), {"A": 3}), 3 * 356)


if __name__ == "__main__":
    unittest.main()
