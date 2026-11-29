"""available_at can be a column plus an explicit delay."""

from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.contracts import SourceSpec
from forecast_anything.discovery.candidates import _resolved
from forecast_anything.sources.calendar_days import delayed_column
from forecast_anything.sources.profiling import _observations_from_rows, _profile
from forecast_anything.temporal import freeze

MAPPING = {
    "series_id": {"constant": "bakery"},
    "event_time": "date",
    "available_at": {"column": "date", "delay": "1d"},
    "revision": {"constant": "1"},
    "value": "units",
    "unit": {"constant": "units"},
    "frequency": {"constant": "1d"},
    "timezone": {"constant": "Europe/Rome"},
    "calendar": {"constant": "gregorian"},
    "missing_values": {"constant": [""]},
}
ROWS = [
    {"date": "2026-11-27", "units": 160},
    {"date": "2026-11-28", "units": 186},
]


def spec(**overrides):
    return SourceSpec(
        source_id="bakery",
        kind="csv",
        location="/data/bakery.csv",
        refresh_seconds=86400,
        mapping={**MAPPING, **overrides},
    )


def test_end_of_day_delay_moves_availability_to_the_next_day():
    first, second = _observations_from_rows(spec(), ROWS)
    assert first.event_time == datetime(2026, 11, 27, tzinfo=UTC)
    assert first.available_at == datetime(2026, 11, 28, tzinfo=UTC)
    assert second.available_at == datetime(2026, 11, 29, tzinfo=UTC)


def test_todays_total_is_not_visible_during_the_day():
    observations = _observations_from_rows(spec(), ROWS)
    midday = freeze(observations, datetime(2026, 11, 28, 12, tzinfo=UTC), ())
    assert [o.event_time.day for o in midday.observations] == [27]
    without_delay = _observations_from_rows(spec(available_at="date"), ROWS)
    leaky = freeze(without_delay, datetime(2026, 11, 28, 12, tzinfo=UTC), ())
    assert [o.event_time.day for o in leaky.observations] == [27, 28]


def test_hour_delay_applies_to_timestamps():
    rows = [{"date": "2026-07-01T18:00:00", "units": 1}]
    (observation,) = _observations_from_rows(
        spec(
            available_at={"column": "date", "delay": "3h"}, frequency={"constant": "1h"}
        ),
        rows,
    )
    assert observation.available_at - observation.event_time == timedelta(hours=3)


@pytest.mark.parametrize(
    "value",
    [
        {"column": "date", "delay": "0d"},
        {"column": "date", "delay": "-1d"},
        {"column": "date", "delay": "1w"},
        {"column": "date", "delay": 1},
        {"column": "date"},
        {"column": "missing", "delay": "1d"},
    ],
)
def test_invalid_delays_stay_unresolved(value):
    assert "available_at" in _profile(spec(available_at=value), ROWS).unresolved


def test_delay_form_is_only_for_available_at():
    profile = _profile(spec(event_time={"column": "date", "delay": "1d"}), ROWS)
    assert "event_time" in profile.unresolved
    assert delayed_column({"column": "date", "delay": "1d"}) == (
        "date",
        timedelta(days=1),
    )


def test_discovery_accepts_the_delay_form():
    profile = _profile(spec(), ROWS).model_copy(update={"source_revision": "r1"})
    assert profile.unresolved == ()
    assert _resolved(profile) == ("bakery", "units", "1d")
