"""ISO 8601 timestamps, vendored from the platform team's common library. Do not edit: overwritten on sync."""

from datetime import datetime, timezone


def parse_timestamp(text):
    """Parse an ISO 8601 timestamp with a UTC offset ("Z" or "+HH:MM") into an aware datetime in UTC."""
    value = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError(f"timestamp without a UTC offset: {text!r}")
    return value.astimezone(timezone.utc)
