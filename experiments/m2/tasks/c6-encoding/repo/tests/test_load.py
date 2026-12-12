import unittest
from pathlib import Path

from contacts.load import by_city, load_contacts
from contacts.models import Contact

DATA = Path(__file__).resolve().parent.parent / "data" / "contacts.csv"


class Load(unittest.TestCase):
    def test_count_and_emails(self):
        contacts = load_contacts(DATA)
        self.assertEqual(
            [c.email for c in contacts],
            ["ada@example.org", "zoe.mueller@example.de", "jose@example.es", "soren@example.dk", "ana@example.mx"],
        )

    def test_first_contact(self):
        self.assertEqual(load_contacts(DATA)[0], Contact("Ada Byron", "ada@example.org", "London"))

    def test_quoted_city(self):
        self.assertEqual(load_contacts(DATA)[1].city, "Portland, OR")


class ByCity(unittest.TestCase):
    def test_groups(self):
        groups = by_city([Contact("B", "b@x", "Oslo"), Contact("A", "a@x", "Oslo"), Contact("C", "c@x", "Rome")])
        self.assertEqual(groups, {"Oslo": ["A", "B"], "Rome": ["C"]})


if __name__ == "__main__":
    unittest.main()
