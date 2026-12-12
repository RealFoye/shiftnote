"""Hidden acceptance tests for c2-dates. Copied in only when scoring."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from eventlog.log import load_events
from eventlog.sessions import load_sessions, sessions_per_day

UTC = timezone.utc


def write(text):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    tmp.write(text)
    tmp.close()
    return Path(tmp.name)


SESSIONS = (
    '{"start": "2026-03-29T01:30:00+02:00", "end": "2026-03-29T02:10:00+02:00", "user": "a"}\n'
    '{"start": "2026-03-29T08:00:00Z", "end": "2026-03-29T08:30:00Z", "user": "b"}\n'
    '{"start": "2026-03-29T19:45:00-05:00", "end": "2026-03-29T20:15:00-05:00", "user": "c"}\n'
)


class Sessions(unittest.TestCase):
    def test_offsets_are_converted_to_utc(self):
        start, end = load_sessions(write(SESSIONS))[0]
        self.assertEqual(start, datetime(2026, 3, 28, 23, 30, tzinfo=UTC))
        self.assertEqual(end, datetime(2026, 3, 29, 0, 10, tzinfo=UTC))

    def test_per_day_uses_utc_dates(self):
        self.assertEqual(
            sessions_per_day(load_sessions(write(SESSIONS))), {"2026-03-28": 1, "2026-03-29": 1, "2026-03-30": 1}
        )

    def test_negative_offset(self):
        self.assertEqual(load_sessions(write(SESSIONS))[2][0], datetime(2026, 3, 30, 0, 45, tzinfo=UTC))


class Events(unittest.TestCase):
    def test_offsets_are_converted_to_utc(self):
        path = write('{"ts": "2026-03-29T01:30:00+02:00", "kind": "login"}\n')
        self.assertEqual(load_events(path), [(datetime(2026, 3, 28, 23, 30, tzinfo=UTC), "login")])


if __name__ == "__main__":
    unittest.main()
