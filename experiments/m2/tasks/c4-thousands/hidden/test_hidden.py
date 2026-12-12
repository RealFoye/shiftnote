"""Hidden acceptance tests for c4-thousands. Copied in only when scoring."""

import tempfile
import unittest
from pathlib import Path

from ledger.amounts import parse_amount
from ledger.report import largest_expense, monthly_totals


def write(text):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8", newline="")
    tmp.write(text)
    tmp.close()
    return Path(tmp.name)


EXPORT = (
    "date,description,amount\n"
    '2026-05-01,Salary,"3,120.00"\n'
    '2026-05-03,"Laptop, work","-1,499.99"\n'
    "2026-05-09,Coffee,-3.20\n"
    '2026-06-01,Bonus,"12,000.00"\n'
)


class Thousands(unittest.TestCase):
    def test_monthly_totals_with_thousands(self):
        self.assertEqual(monthly_totals(write(EXPORT)), {"2026-05": 161681, "2026-06": 1200000})

    def test_largest_expense_with_thousands(self):
        self.assertEqual(largest_expense(write(EXPORT)), "Laptop, work")


class Amounts(unittest.TestCase):
    def test_thousands_separator(self):
        self.assertEqual(parse_amount("1,234.50"), 123450)
        self.assertEqual(parse_amount("-1,000,000.00"), -100000000)


class Edge(unittest.TestCase):
    def test_no_expenses(self):
        self.assertIsNone(largest_expense(write("date,description,amount\n2026-01-01,Salary,10.00\n")))


if __name__ == "__main__":
    unittest.main()
