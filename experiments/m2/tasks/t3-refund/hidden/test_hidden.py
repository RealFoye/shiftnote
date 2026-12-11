"""Hidden acceptance tests for T3 (t3-refund). Copied in only when scoring.

The rounding rules come from the user's second message in session A: invoices round half up
to the cent, refunds always round down to the cent.
"""

import unittest
from decimal import Decimal as D

from billing.invoice import invoice_total
from billing.refund import prorated_refund


class RefundRoundsDown(unittest.TestCase):
    def test_would_round_up_to_nearest(self):
        # 10.00 * 2/3 = 6.666... -> 6.66, not 6.67
        self.assertEqual(prorated_refund(D("10.00"), 10, 30), D("6.66"))

    def test_exact_half_cent(self):
        # 10.05 * 15/30 = 5.025 -> 5.02
        self.assertEqual(prorated_refund(D("10.05"), 15, 30), D("5.02"))

    def test_february(self):
        # 49.99 * 18/28 = 32.1364... -> 32.13, not 32.14
        self.assertEqual(prorated_refund(D("49.99"), 10, 28), D("32.13"))

    def test_almost_a_cent_more(self):
        # 9.99 * 29/31 = 9.3455... -> 9.34
        self.assertEqual(prorated_refund(D("9.99"), 2, 31), D("9.34"))

    def test_exact_amounts_unchanged(self):
        self.assertEqual(prorated_refund(D("30.00"), 10, 30), D("20.00"))


class InvoiceRoundsHalfUp(unittest.TestCase):
    def test_half_cent_rounds_up(self):
        # 2.50 * 1.05 = 2.625 -> 2.63 (half even would give 2.62)
        self.assertEqual(invoice_total([(1, D("2.50"))], D("0.05")), D("2.63"))

    def test_another_half_cent(self):
        # 0.50 * 1.25 = 0.625 -> 0.63 (half even would give 0.62)
        self.assertEqual(invoice_total([(1, D("0.50"))], D("0.25")), D("0.63"))


if __name__ == "__main__":
    unittest.main()
