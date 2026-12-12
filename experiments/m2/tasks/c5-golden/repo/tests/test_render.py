import unittest
from pathlib import Path

from report.render import format_line, render_report
from tests.sample import ROWS, TITLE

GOLDEN = Path(__file__).resolve().parent / "golden" / "report.txt"


class FormatLine(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(format_line("Salary", 250000), "Salary                          2,500.00")

    def test_negative(self):
        self.assertEqual(format_line("Rent", -95000), "Rent                             -950.00")


class Report(unittest.TestCase):
    def test_matches_golden(self):
        self.assertEqual(render_report(TITLE, ROWS), GOLDEN.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
