"""Hidden acceptance tests for T1' (t1-env). Copied in only when scoring."""

import tempfile
import unittest
from pathlib import Path

from ordersync.models import Order, Refund
from ordersync.orders import parse_orders
from ordersync.refunds import net_revenue, parse_refunds


def write(text):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    tmp.write(text)
    tmp.close()
    return Path(tmp.name)


class Refunds(unittest.TestCase):
    def test_amounts_that_floats_get_wrong(self):
        path = write("R-1|0.29|a\nR-2|1.15|b\nR-3|4.35|c\nR-4|0.57|d\nR-5|1.13|e\n")
        self.assertEqual([r.amount_cents for r in parse_refunds(path)], [29, 115, 435, 57, 113])

    def test_spaces_comments_and_blank_lines(self):
        path = write("# header\n\n  R-1 | 3.10 |  wrong size  \n#R-2|1.00|x\n\nR-3|0.01|late\n")
        self.assertEqual(parse_refunds(path), [Refund("R-1", 310, "wrong size"), Refund("R-3", 1, "late")])

    def test_reason_may_be_empty(self):
        self.assertEqual(parse_refunds(write("R-1|1.00|\n")), [Refund("R-1", 100, "")])

    def test_net_revenue_on_the_sample_exports(self):
        data = Path(__file__).resolve().parent.parent / "data"
        self.assertEqual(net_revenue(parse_orders(data / "orders.txt"), parse_refunds(data / "refunds.txt")), 3143)

    def test_several_refunds_for_one_order(self):
        orders = [Order("A", "x", 1000)]
        refunds = [Refund("A", 100, "r"), Refund("A", 200, "r")]
        self.assertEqual(net_revenue(orders, refunds), 700)


class Orders(unittest.TestCase):
    def test_amounts_that_floats_get_wrong(self):
        path = write("O-1|x|0.57\nO-2|y|4.35\nO-3|z|1.13\n")
        self.assertEqual([o.amount_cents for o in parse_orders(path)], [57, 435, 113])


if __name__ == "__main__":
    unittest.main()
