"""Hidden acceptance tests for c6-encoding. Copied in only when scoring."""

import unittest
from pathlib import Path

from contacts.load import by_city, load_contacts

DATA = Path(__file__).resolve().parent.parent / "data" / "contacts.csv"


class Names(unittest.TestCase):
    def test_names_kept_exactly(self):
        self.assertEqual(
            [c.name for c in load_contacts(DATA)],
            ["Ada Byron", "Zoë Müller", "José Núñez", "Søren Berg", "Ana López"],
        )

    def test_by_city_on_the_export(self):
        self.assertEqual(
            by_city(load_contacts(DATA)),
            {
                "London": ["Ada Byron", "Søren Berg"],
                "Portland, OR": ["Zoë Müller"],
                "Sevilla": ["Ana López", "José Núñez"],
            },
        )


if __name__ == "__main__":
    unittest.main()
