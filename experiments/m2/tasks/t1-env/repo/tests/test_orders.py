import unittest
from pathlib import Path

from ordersync.models import Order
from ordersync.orders import parse_orders

DATA = Path(__file__).resolve().parent.parent / "data"


class ParseOrders(unittest.TestCase):
    def test_sample_export(self):
        self.assertEqual(
            parse_orders(DATA / "orders.txt"),
            [
                Order("A-1001", "Ada Lovelace", 1250),
                Order("A-1002", "Grace Hopper", 29),
                Order("A-1003", "Alan Turing", 115),
                Order("A-1004", "Katherine Johnson", 10000),
                Order("A-1005", "Edsger Dijkstra", 1999),
            ],
        )


if __name__ == "__main__":
    unittest.main()
