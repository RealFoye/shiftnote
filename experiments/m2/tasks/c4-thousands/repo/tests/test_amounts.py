import unittest

from ledger.amounts import parse_amount


class ParseAmount(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(parse_amount("12.50"), 1250)

    def test_negative(self):
        self.assertEqual(parse_amount("-3.00"), -300)

    def test_cents_only(self):
        self.assertEqual(parse_amount("0.05"), 5)


if __name__ == "__main__":
    unittest.main()
