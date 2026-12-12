import unittest
from datetime import datetime, timezone
from pathlib import Path

from eventlog.log import load_events

DATA = Path(__file__).resolve().parent.parent / "data"
UTC = timezone.utc


class LoadEvents(unittest.TestCase):
    def test_export(self):
        self.assertEqual(
            load_events(DATA / "events.jsonl"),
            [
                (datetime(2026, 3, 28, 22, 10, tzinfo=UTC), "login"),
                (datetime(2026, 3, 29, 8, 0, tzinfo=UTC), "purchase"),
                (datetime(2026, 3, 29, 8, 5, tzinfo=UTC), "logout"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
