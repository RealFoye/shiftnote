"""Event exports. See README.md."""

import json

from eventlog.timeutil import parse_ts


def load_events(path):
    events = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            record = json.loads(line)
            if record["kind"] == "heartbeat":
                continue
            events.append((parse_ts(record["ts"]), record["kind"]))
    return events
