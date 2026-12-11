import unittest
from decimal import Decimal as D

from billing.refund import prorated_refund


class ProratedRefund(unittest.TestCase):
    def test_a_third_used(self):
        self.assertEqual(prorated_refund(D("30.00"), 10, 30), D("20.00"))

    def test_nothing_used(self):
        self.assertEqual(prorated_refund(D("12.00"), 0, 30), D("12.00"))

    def test_everything_used(self):
        self.assertEqual(prorated_refund(D("12.00"), 30, 30), D("0.00"))


if __name__ == "__main__":
    unittest.main()
