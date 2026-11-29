"""Daily sources whose time columns hold dates without a time of day."""

import re
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from ..contracts import SourceSpec

DATE_ONLY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
CALENDAR_DAY_ASSUMPTION = (
    "Date-only values on a daily grid are calendar days, represented at 00:00 UTC "
    "of that date; the declared timezone applies to values with a time of day."
)


def is_daily(spec: SourceSpec) -> bool:
    value = spec.mapping.get("frequency")
    if not isinstance(value, dict) or set(value) != {"constant"}:
        return False
    frequency = value["constant"]
    return isinstance(frequency, str) and (
        frequency == "D" or re.fullmatch(r"[1-9][0-9]*d", frequency) is not None
    )


def uses_calendar_days(spec: SourceSpec, rows) -> bool:
    """Whether any mapped time column holds date-only values on a daily grid."""
    if not is_daily(spec):
        return False
    columns = [
        spec.mapping[role]
        for role in ("event_time", "available_at")
        if isinstance(spec.mapping.get(role), str)
    ]
    return any(
        isinstance(row.get(column), str) and DATE_ONLY.fullmatch(row[column])
        for row in rows
        for column in columns
    )


def calendar_day_assumptions(spec: SourceSpec, rows) -> tuple[str, ...]:
    return (CALENDAR_DAY_ASSUMPTION,) if uses_calendar_days(spec, rows) else ()


def parse_timestamp(
    value: Any, zone: ZoneInfo, *, calendar_day: bool = False
) -> datetime:
    if not isinstance(value, str):
        raise ValueError
    if calendar_day and DATE_ONLY.fullmatch(value):
        # A calendar day has no instant. Anchoring it to local midnight would make
        # consecutive days 23 or 25 hours apart across DST changes, so it is kept
        # as the same date at 00:00 UTC; the date itself never shifts.
        return datetime.fromisoformat(value).replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None and parsed.utcoffset() is not None:
        return parsed
    first, second = (
        parsed.replace(tzinfo=zone, fold=0),
        parsed.replace(tzinfo=zone, fold=1),
    )
    if first.utcoffset() != second.utcoffset():
        raise ValueError("ambiguous or nonexistent local time")
    if first.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != parsed:
        raise ValueError("nonexistent local time")
    return first
