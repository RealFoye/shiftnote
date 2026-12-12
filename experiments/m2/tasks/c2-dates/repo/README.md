# eventlog

Reads the app's JSON Lines exports in `data/`.

- `load_events(path)` in `eventlog/log.py` returns the events of an event export as a list of `(timestamp, kind)` pairs, in file order. Blank lines are skipped, and so are events whose kind is `heartbeat`.
- `load_sessions(path)` in `eventlog/sessions.py` returns the sessions of a session export as a list of `(start, end)` pairs, in file order. Blank lines are skipped.
- `sessions_per_day(sessions)` in `eventlog/sessions.py` returns a dict from the UTC date a session starts on (`"YYYY-MM-DD"`) to the number of sessions starting that day.

All timestamps returned are timezone-aware `datetime`s in UTC. In the exports they are ISO 8601 with a UTC offset, e.g. `2026-03-29T01:30:00+02:00` or `2026-03-29T08:00:00Z`; the field is `ts` in event exports and `start` / `end` in session exports. `vendor/tsparse.py` is vendored from the platform team.

Run the tests with `python3 -m unittest discover -s tests`. Standard library only.
