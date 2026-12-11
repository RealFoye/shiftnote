import unittest
from decimal import Decimal as D

from billing.invoice import invoice_total


class InvoiceTotal(unittest.TestCase):
    def test_single_line(self):
        self.assertEqual(invoice_total([(2, D("10.00"))], tax_rate=D("0.19")), D("23.80"))

    def test_several_lines(self):
        self.assertEqual(invoice_total([(1, D("9.99")), (3, D("0.50"))], tax_rate=D("0.07")), D("12.29"))

    def test_no_lines(self):
        self.assertEqual(invoice_total([], tax_rate=D("0.19")), D("0.00"))


if __name__ == "__main__":
    unittest.main()
