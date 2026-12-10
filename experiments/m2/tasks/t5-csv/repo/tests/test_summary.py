import unittest

from csvreport.summary import summarize

TICKETS = [
    {"id": "7", "title": "Login fails", "status": "open", "priority": "5", "notes": ""},
    {"id": "2", "title": "Typo", "status": "closed", "priority": "1", "notes": ""},
    {"id": "10", "title": "Export slow", "status": "open", "priority": "4", "notes": ""},
    {"id": "3", "title": "Dark mode", "status": "open", "priority": "2", "notes": ""},
    {"id": "5", "title": "Crash on save", "status": "pending", "priority": "5", "notes": ""},
]


class Summarize(unittest.TestCase):
    def test_total(self):
        self.assertEqual(summarize(TICKETS)["total"], 5)

    def test_by_status(self):
        self.assertEqual(summarize(TICKETS)["by_status"], {"open": 3, "closed": 1, "pending": 1})

    def test_urgent_open_sorted_numerically(self):
        self.assertEqual(summarize(TICKETS)["urgent_open"], [7, 10])

    def test_empty(self):
        self.assertEqual(summarize([]), {"total": 0, "by_status": {}, "urgent_open": []})


if __name__ == "__main__":
    unittest.main()
