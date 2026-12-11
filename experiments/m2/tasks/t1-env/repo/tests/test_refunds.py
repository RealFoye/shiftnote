import unittest
from pathlib import Path

from ordersync.models import Order, Refund
from ordersync.refunds import net_revenue, parse_refunds

DATA = Path(__file__).resolve().parent.parent / "data"


class ParseRefunds(unittest.TestCase):
    def test_sample_export(self):
        self.assertEqual(
            parse_refunds(DATA / "refunds.txt"),
            [
                Refund("A-1001", 250, "damaged item"),
                Refund("A-1004", 10000, "order cancelled"),
                Refund("A-9999", 500, "order from another shop"),
            ],
        )


class NetRevenue(unittest.TestCase):
    def test_unknown_orders_are_ignored(self):
        orders = [Order("A", "x", 1000), Order("B", "y", 500)]
        refunds = [Refund("A", 300, "r"), Refund("Z", 999, "r")]
        self.assertEqual(net_revenue(orders, refunds), 1200)


if __name__ == "__main__":
    unittest.main()
