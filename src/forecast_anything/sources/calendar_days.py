"""Daily sources whose time columns hold dates without a time of day."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..contracts import SourceSpec

DATE_ONLY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
CALENDAR_DAY_ASSUMPTION = (
    "Date-only values on a daily grid are calendar days, represented at 00:00 UTC "
    "of that date; the declared timezone applies to values with a time of day."
)


_DELAY = re.compile(r"([1-9][0-9]{0,3})([hd])")


def delayed_column(value) -> tuple[str, timedelta] | None:
    """Parse an available_at of the form {"column": name, "delay": "<n>h|<n>d"}.

    The value becomes usable the stated delay after the column's time, for
    example "1d" for a daily total that is only known at the end of its day.
    """
    if not isinstance(value, dict) or set(value) != {"column", "delay"}:
        return None
    column, delay = value["column"], value["delay"]
    match = _DELAY.fullmatch(delay) if isinstance(delay, str) else None
    if not isinstance(column, str) or not column or match is None:
        return None
    amount, unit = int(match.group(1)), match.group(2)
    return column, timedelta(**{"hours" if unit == "h" else "days": amount})


def without_delay(role: str, value) -> tuple[object, timedelta]:
    """Split an available_at delay form into its column and delay."""
    delayed = delayed_column(value) if role == "available_at" else None
    return delayed if delayed is not None else (value, timedelta(0))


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
    columns = []
    for role in ("event_time", "available_at"):
        value = spec.mapping.get(role)
        delayed = delayed_column(value)
        if isinstance(value, str):
            columns.append(value)
        elif delayed is not None:
            columns.append(delayed[0])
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
