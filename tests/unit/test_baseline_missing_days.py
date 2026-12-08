"""Seasonal naive falls back to the same seasonal position when the last season has a gap."""

from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.contracts import DomainError, ForecastRequest, Observation
from forecast_anything.providers.baseline import SeasonalNaiveProvider
from forecast_anything.temporal import freeze

T = datetime(2026, 12, 8, tzinfo=UTC)
PERIOD = 7
FALLBACK = "seasonal_naive missing_day_fallback"


def _snapshot(series):
    """Daily observations per series ending the day before ``T``; equal lengths."""
    observations = []
    for series_id, values in series.items():
        observations.extend(
            Observation(
                series_id=series_id,
                event_time=T - timedelta(days=len(values) - index),
                available_at=T,
                revision="1",
                value=value,
                unit="count",
            )
            for index, value in enumerate(values)
        )
    return freeze(tuple(observations), T)


def _forecast(series, *, horizon=PERIOD, period=PERIOD):
    return SeasonalNaiveProvider(period).forecast(
        ForecastRequest(
            snapshot=_snapshot(series),
            horizon=horizon,
            frequency="1d",
            known_future=None,
        )
    )


def _five_weeks(gaps_back):
    """Values equal their index, with seasonal position 3 blank ``gaps_back`` periods back.

    Position 3 of the last season is index ``len - PERIOD + 3``; ``k`` periods back
    is ``len - k * PERIOD + 3``. Index 10 is the value four periods back.
    """
    values = [float(index) for index in range(5 * PERIOD)]
    for periods_back in gaps_back:
        values[len(values) - periods_back * PERIOD + 3] = None
    return values


def test_gap_in_last_season_uses_the_previous_season_and_records_it():
    previous = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0]
    last = [11.0, 21.0, 31.0, None, 51.0, 61.0, 71.0]
    result = _forecast({"npm": previous + last})

    assert result.point == ((11.0, 21.0, 31.0, 40.0, 51.0, 61.0, 71.0),)
    assert (
        result.assumptions[-2]
        == "seasonal_naive period=7; fixed UTC calendar; no imputation"
    )
    assert result.assumptions[-1].startswith(FALLBACK)
    assert (
        "series npm: 1 position(s), deepest 2 period(s) back" in result.assumptions[-1]
    )


def test_fallback_reaches_the_deepest_allowed_period():
    values = _five_weeks(gaps_back=(1, 2, 3))
    result = _forecast({"npm": values})

    # Position 3 comes from four periods back (index 10), the window's limit.
    assert result.point == ((28.0, 29.0, 30.0, 10.0, 32.0, 33.0, 34.0),)
    assert "deepest 4 period(s) back" in result.assumptions[-1]


def test_all_candidates_missing_within_the_window_raises_missing_observation():
    values = _five_weeks(gaps_back=(1, 2, 3, 4))
    # Four periods back is the window's limit; the observed value five back is not used.
    assert values[len(values) - 5 * PERIOD + 3] == 3.0
    with pytest.raises(DomainError, match="missing_observation"):
        _forecast({"npm": values})


def test_all_missing_history_raises_missing_observation():
    with pytest.raises(DomainError, match="missing_observation"):
        _forecast({"npm": [None] * (2 * PERIOD)})


def test_no_missing_values_keeps_the_previous_output_and_assumptions():
    result = _forecast({"npm": [1.0, 2.0, 3.0, 4.0]}, horizon=3, period=2)

    assert result.point == ((3.0, 4.0, 3.0),)
    assert result.assumptions == (
        "seasonal_naive period=2; fixed UTC calendar; no imputation",
    )


def test_gap_outside_the_repeated_season_changes_nothing():
    clean = [
        10.0,
        20.0,
        30.0,
        40.0,
        50.0,
        60.0,
        70.0,
        11.0,
        21.0,
        31.0,
        41.0,
        51.0,
        61.0,
        71.0,
    ]
    with_old_gap = list(clean)
    with_old_gap[2] = None

    assert _forecast({"npm": with_old_gap}).point == _forecast({"npm": clean}).point
    assert (
        _forecast({"npm": with_old_gap}).assumptions
        == _forecast({"npm": clean}).assumptions
    )
    assert not any(
        a.startswith(FALLBACK) for a in _forecast({"npm": with_old_gap}).assumptions
    )


def test_gap_at_an_unrepeated_position_is_not_needed():
    # Horizon 3 repeats positions 0-2 only, so a blank at position 5 is not used.
    values = [float(index) for index in range(2 * PERIOD)]
    values[PERIOD + 5] = None
    result = _forecast({"npm": values}, horizon=3)

    assert result.point == ((7.0, 8.0, 9.0),)
    assert not any(a.startswith(FALLBACK) for a in result.assumptions)


def test_fallback_is_recorded_only_for_the_series_that_needed_it():
    clean = [float(index) for index in range(2 * PERIOD)]
    gapped = list(clean)
    gapped[PERIOD + 3] = None
    result = _forecast({"a": clean, "b": gapped})

    assert result.series_ids == ("a", "b")
    assert result.point[0] == (7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0)
    assert result.point[1] == (7.0, 8.0, 9.0, 3.0, 11.0, 12.0, 13.0)
    assert "series b: 1 position(s)" in result.assumptions[-1]
    assert "series a" not in result.assumptions[-1]
