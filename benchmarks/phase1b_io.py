"""Shared row format for phase1b preparation sources."""

from datetime import UTC, datetime

FIELDS = ("series_id", "event_time", "available_at", "value", "unit")


def row(series_id, event_time: datetime, value, unit):
    time = event_time.astimezone(UTC).isoformat()
    return {
        "series_id": series_id,
        "event_time": time,
        "available_at": time,
        "value": "" if value is None else value,
        "unit": unit,
    }
