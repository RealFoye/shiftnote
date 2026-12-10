import unittest
from pathlib import Path

from csvreport.loader import load_tickets
from csvreport.summary import summarize

DATA = Path(__file__).resolve().parent.parent / "data" / "tickets.csv"


class LoadTickets(unittest.TestCase):
    def setUp(self):
        self.tickets = load_tickets(DATA)

    def test_one_dict_per_ticket(self):
        self.assertEqual(len(self.tickets), 12)
        self.assertEqual(list(self.tickets[0]), ["id", "title", "status", "priority", "notes"])

    def test_multiline_notes(self):
        ticket = next(t for t in self.tickets if t["id"] == "4")
        self.assertEqual(ticket["notes"], 'Customer wrote:\n"It crashed, twice."\nCould not reproduce yet.')

    def test_summary_of_the_export(self):
        self.assertEqual(summarize(self.tickets)["total"], 12)


if __name__ == "__main__":
    unittest.main()
