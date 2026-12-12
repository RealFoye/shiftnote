import unittest

from catalog.store import Store


class GetPrice(unittest.TestCase):
    def test_standard_rate(self):
        self.assertEqual(Store({"A": 1000}, {}).get_price("A"), 1190)

    def test_reduced_rate(self):
        self.assertEqual(Store({"B": 1000}, {"B": 7}).get_price("B"), 1070)

    def test_half_cent_rounds_up(self):
        self.assertEqual(Store({"C": 1050}, {}).get_price("C"), 1250)


if __name__ == "__main__":
    unittest.main()
