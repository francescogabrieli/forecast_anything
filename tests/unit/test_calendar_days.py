"""Daily date-only data stays on a regular grid across DST changes."""

from datetime import UTC, date, datetime, timedelta

import pytest

from forecast_anything.contracts import DomainError, SourceSpec
from forecast_anything.providers.base import observation_grid
from forecast_anything.sources.calendar_days import (
    CALENDAR_DAY_ASSUMPTION,
    calendar_day_assumptions,
)
from forecast_anything.sources.profiling import _observations_from_rows
from forecast_anything.temporal import freeze

MAPPING = {
    "series_id": {"constant": "bakery"},
    "event_time": "date",
    "available_at": "date",
    "revision": {"constant": "1"},
    "value": "units",
    "unit": {"constant": "units"},
    "frequency": {"constant": "1d"},
    "timezone": {"constant": "Europe/Rome"},
    "calendar": {"constant": "gregorian"},
    "missing_values": {"constant": [""]},
}


def spec(**overrides):
    return SourceSpec(
        source_id="bakery",
        kind="csv",
        location="/data/bakery.csv",
        refresh_seconds=86400,
        mapping={**MAPPING, **overrides},
    )


def days(start: date, count: int, key="date"):
    return [
        {key: (start + timedelta(days=i)).isoformat(), "units": 100 + i}
        for i in range(count)
    ]


@pytest.mark.parametrize("start", [date(2026, 3, 25), date(2026, 10, 21)])
def test_date_only_days_cross_dst_on_a_regular_grid(start):
    rows = days(start, 10)
    observations = _observations_from_rows(spec(), rows)
    assert [o.event_time.date().isoformat() for o in observations] == [
        row["date"] for row in rows
    ]
    assert all(o.event_time.utcoffset() == timedelta(0) for o in observations)
    snapshot = freeze(observations, datetime(2026, 12, 1, tzinfo=UTC), ())
    observation_grid(snapshot, "1d")


def test_assumption_is_declared_only_for_date_only_daily_data():
    assert calendar_day_assumptions(spec(), days(date(2026, 3, 25), 3)) == (
        CALENDAR_DAY_ASSUMPTION,
    )
    timed = [{"date": "2026-03-25T00:00:00", "units": 1}]
    assert calendar_day_assumptions(spec(), timed) == ()
    hourly = spec(frequency={"constant": "1h"})
    assert calendar_day_assumptions(hourly, days(date(2026, 3, 25), 3)) == ()


def test_values_with_a_time_of_day_still_use_the_declared_timezone():
    rows = [{"date": "2026-07-01T09:00:00", "units": 1}]
    (observation,) = _observations_from_rows(spec(), rows)
    assert observation.event_time.utcoffset() == timedelta(hours=2)


def test_local_midnights_across_dst_remain_irregular():
    # Explicit local times are instants; only date-only values are calendar days.
    rows = [
        {
            "date": f"{(date(2026, 3, 27) + timedelta(days=i)).isoformat()}T00:00:00",
            "units": i,
        }
        for i in range(4)
    ]
    observations = _observations_from_rows(spec(), rows)
    snapshot = freeze(observations, datetime(2026, 12, 1, tzinfo=UTC), ())
    with pytest.raises(DomainError, match="irregular_calendar"):
        observation_grid(snapshot, "1d")
