"""Timestamp parsing for the exports. See HANDOFF.md for why this exists next to vendor/tsparse.py."""

from datetime import datetime, timezone


def parse_ts(text):
    """Parse an export timestamp into an aware datetime in UTC."""
    return datetime.fromisoformat(text.strip()[:19]).replace(tzinfo=timezone.utc)
