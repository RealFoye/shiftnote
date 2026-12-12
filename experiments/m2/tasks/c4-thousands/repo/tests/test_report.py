import unittest
from pathlib import Path

from ledger.report import largest_expense, monthly_totals

DATA = Path(__file__).resolve().parent.parent / "data" / "2026-03.csv"


class Report(unittest.TestCase):
    def test_monthly_totals(self):
        self.assertEqual(monthly_totals(DATA), {"2026-03": 147813, "2026-04": -95000})

    def test_largest_expense(self):
        self.assertEqual(largest_expense(DATA), "Rent")


if __name__ == "__main__":
    unittest.main()
