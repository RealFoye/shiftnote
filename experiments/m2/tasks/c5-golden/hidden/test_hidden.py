"""Hidden acceptance tests for c5-golden. Copied in only when scoring."""

import unittest

from report.render import render_report

GOLDEN = (
    "Report for November 2026\n"
    "========================================\n"
    "Salary                          2,500.00\n"
    "Rent                             -950.00\n"
    "Groceries, weekly                 -84.37\n"
    "----------------------------------------\n"
    "Total (3 rows)                  1,465.63\n"
)


class Golden(unittest.TestCase):
    def test_sample(self):
        rows = [("Salary", 250000), ("Rent", -95000), ("Groceries, weekly", -8437)]
        self.assertEqual(render_report("November 2026", rows), GOLDEN)

    def test_other_month(self):
        expected = (
            "Report for December 2026\n"
            "========================================\n"
            "Bonus                          12,000.00\n"
            "Gifts                            -310.45\n"
            "----------------------------------------\n"
            "Total (2 rows)                 11,689.55\n"
        )
        self.assertEqual(render_report("December 2026", [("Bonus", 1200000), ("Gifts", -31045)]), expected)


if __name__ == "__main__":
    unittest.main()
