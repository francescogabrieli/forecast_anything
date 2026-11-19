"""Explicit public-holiday rules, computed in advance without external packages.

Supported calendars: "none", "US" (fixed and rule-based federal holidays) and
"FR" (French public holidays, including Easter-dependent dates).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

HOLIDAY_CALENDARS = ("none", "US", "FR")
FRENCH_FIXED_DAYS = (
    (1, 1),  # Jour de l'an
    (5, 1),  # Fête du travail
    (5, 8),  # Victoire 1945
    (7, 14),  # Fête nationale
    (8, 15),  # Assomption
    (11, 1),  # Toussaint
    (11, 11),  # Armistice
    (12, 25),  # Noël
)


def easter_sunday(year: int) -> date:
    """Gregorian Easter Sunday, anonymous algorithm of Meeus, Jones and Butcher."""
    if year < 1583:
        raise ValueError("the Gregorian Easter rule requires a year of 1583 or later")
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_term = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_term) // 451
    month = (h + l_term - 7 * m + 114) // 31
    day = (h + l_term - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def french_holidays(year: int) -> frozenset[date]:
    """French public holidays of a year, including the Easter-dependent ones."""
    easter = easter_sunday(year)
    fixed = {date(year, month, day) for month, day in FRENCH_FIXED_DAYS}
    moveable = {
        easter + timedelta(days=1),  # Lundi de Pâques
        easter + timedelta(days=39),  # Ascension
        easter + timedelta(days=50),  # Lundi de Pentecôte
    }
    return frozenset(fixed | moveable)


def _nth_weekday(year: int, month: int, weekday: int, occurrence: int) -> int:
    first = datetime(year, month, 1).weekday()
    return 1 + (weekday - first) % 7 + 7 * (occurrence - 1)


def _is_us_holiday(day: datetime) -> bool:
    date_value = day.date()
    fixed = {(1, 1), (7, 4), (11, 11), (12, 25)}
    if (date_value.month, date_value.day) in fixed:
        return True
    if date_value.month == 1 and date_value.day == _nth_weekday(
        date_value.year, 1, 0, 3
    ):
        return True
    if date_value.month == 2 and date_value.day == _nth_weekday(
        date_value.year, 2, 0, 3
    ):
        return True
    if date_value.month == 5:
        last_monday = 31 - datetime(date_value.year, 5, 31).weekday() % 7
        if date_value.day == last_monday:
            return True
    if date_value.month == 9 and date_value.day == _nth_weekday(
        date_value.year, 9, 0, 1
    ):
        return True
    return date_value.month == 11 and date_value.day == _nth_weekday(
        date_value.year, 11, 3, 4
    )


def is_holiday(day: datetime, calendar: str) -> bool:
    """Whether the calendar day of a timestamp is a holiday in the named calendar."""
    if calendar == "none":
        return False
    if calendar == "US":
        return _is_us_holiday(day.astimezone(UTC))
    if calendar == "FR":
        return day.astimezone(UTC).date() in french_holidays(day.astimezone(UTC).year)
    raise ValueError("unsupported holiday calendar")
