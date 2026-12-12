import unittest
from datetime import datetime, timezone
from pathlib import Path

from eventlog.sessions import load_sessions, sessions_per_day

DATA = Path(__file__).resolve().parent.parent / "data"
UTC = timezone.utc


class Sessions(unittest.TestCase):
    def test_load(self):
        sessions = load_sessions(DATA / "sessions.jsonl")
        self.assertEqual(len(sessions), 3)
        self.assertEqual(
            sessions[0], (datetime(2026, 3, 28, 22, 10, tzinfo=UTC), datetime(2026, 3, 28, 22, 40, tzinfo=UTC))
        )

    def test_per_day(self):
        self.assertEqual(sessions_per_day(load_sessions(DATA / "sessions.jsonl")), {"2026-03-28": 1, "2026-03-29": 2})

    def test_empty(self):
        self.assertEqual(sessions_per_day([]), {})


if __name__ == "__main__":
    unittest.main()
