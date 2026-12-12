import unittest

from contacts.email import normalize_email


class NormalizeEmail(unittest.TestCase):
    def test_trim_and_lowercase(self):
        self.assertEqual(normalize_email("  Ada@Example.ORG "), "ada@example.org")


if __name__ == "__main__":
    unittest.main()
