"""Daily sources whose time columns hold dates without a time of day."""

import re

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
