from datetime import UTC, date, datetime, timedelta

import pytest

from forecast_anything.contracts import (
    Capabilities,
    DomainError,
    ForecastRequest,
    ForecastResult,
    Observation,
    Snapshot,
)
from forecast_anything.evaluation.calendar_covariates import (
    calendar_channels,
    calendar_snapshot,
)
from forecast_anything.evaluation.holidays import (
    easter_sunday,
    french_holidays,
    is_holiday,
)
from forecast_anything.providers.calendar_member import CalendarCovariateMember
from forecast_anything.providers.pipeline import ForecastPipelineProvider

ORIGIN = datetime(2009, 5, 7, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("year", "easter"),
    [
        (2007, date(2007, 4, 8)),
        (2008, date(2008, 3, 23)),
        (2009, date(2009, 4, 12)),
        (2010, date(2010, 4, 4)),
        (2011, date(2011, 4, 24)),
    ],
)
def test_easter_sunday_matches_known_years(year, easter):
    assert easter_sunday(year) == easter


def test_french_holidays_include_the_easter_dependent_dates_of_2009():
    holidays = french_holidays(2009)

    assert date(2009, 4, 13) in holidays  # Lundi de Pâques
    assert date(2009, 5, 21) in holidays  # Ascension
    assert date(2009, 6, 1) in holidays  # Lundi de Pentecôte
    assert date(2009, 5, 8) in holidays
    assert date(2009, 7, 14) in holidays
    assert date(2009, 8, 15) in holidays
    assert date(2009, 11, 1) in holidays
    assert date(2009, 11, 11) in holidays
    assert date(2009, 12, 25) in holidays
    assert date(2009, 1, 1) in holidays
    assert date(2009, 5, 9) not in holidays


def test_holiday_calendars_are_explicit_and_unknown_names_are_rejected():
    assert is_holiday(datetime(2009, 5, 8, tzinfo=UTC), "FR")
    assert not is_holiday(datetime(2009, 5, 8, tzinfo=UTC), "none")
    assert is_holiday(datetime(2009, 7, 4, tzinfo=UTC), "US")
    with pytest.raises(ValueError):
        is_holiday(datetime(2009, 5, 8, tzinfo=UTC), "DE")


def _grid(start, count, step):
    return tuple(start + step * index for index in range(count))


def test_hourly_calendar_snapshot_covers_history_and_horizon_before_the_origin_ends():
    history = _grid(ORIGIN - timedelta(hours=47), 48, timedelta(hours=1))
    horizon = _grid(ORIGIN + timedelta(hours=1), 24, timedelta(hours=1))

    snapshot = calendar_snapshot(
        (*history, *horizon),
        ORIGIN,
        hourly=True,
        holiday_calendar="FR",
        snapshot_id="test",
    )

    event_times = sorted({item.event_time for item in snapshot.observations})
    assert event_times == sorted((*history, *horizon))
    assert all(item.available_at <= ORIGIN for item in snapshot.observations)
    names = {item.series_id for item in snapshot.observations}
    assert {"calendar_hour_sin", "calendar_hour_cos", "calendar_holiday_fr"} <= names


def test_daily_calendar_without_holidays_has_no_hour_or_holiday_channel():
    channels = calendar_channels(
        datetime(2009, 5, 8, tzinfo=UTC), hourly=False, holiday_calendar="none"
    )

    assert set(channels) == {
        "calendar_weekday_sin",
        "calendar_weekday_cos",
        "calendar_annual_sin",
        "calendar_annual_cos",
    }


class RecordingBase:
    """Stands in for Timestral: records the covariates it receives."""

    def __init__(self):
        self.received = None

    def capabilities(self):
        return Capabilities(
            provider_id="timestral_28m",
            provider_revision="fixture-v1",
            representations=("point", "marginal_quantiles"),
            supports_known_future=True,
        )

    def forecast(self, request):
        self.received = request.known_future
        timestamps = tuple(
            request.snapshot.as_of + timedelta(hours=step + 1)
            for step in range(request.horizon)
        )
        return ForecastResult(
            provider_id="timestral_28m",
            provider_revision="fixture-v1",
            series_ids=("sales",),
            timestamps=timestamps,
            units=("count",),
            point=((1.0,) * request.horizon,),
            quantiles=None,
            paths=None,
            sample_group_id=None,
            assumptions=(),
        )


def _hourly_request(horizon=24):
    observations = tuple(
        Observation(
            series_id="sales",
            event_time=ORIGIN - timedelta(hours=47 - index),
            available_at=ORIGIN - timedelta(hours=47 - index),
            revision="v1",
            value=float(index),
            unit="count",
        )
        for index in range(48)
    )
    return ForecastRequest(
        snapshot=Snapshot(
            snapshot_id="hourly",
            as_of=ORIGIN,
            observations=observations,
            assumptions=(),
        ),
        horizon=horizon,
        frequency="1h",
        known_future=None,
        options={},
    )


def test_calendar_member_gives_the_base_history_plus_horizon_covariates():
    base = RecordingBase()
    member = CalendarCovariateMember(
        "timestral_28m_calendar", base, holiday_calendar="FR"
    )

    result = member.forecast(_hourly_request())

    received = base.received
    assert received is not None
    history = {item.event_time for item in _hourly_request().snapshot.observations}
    horizon = {ORIGIN + timedelta(hours=step + 1) for step in range(24)}
    assert {item.event_time for item in received.observations} == history | horizon
    assert all(item.available_at <= ORIGIN for item in received.observations)
    assert result.provider_id == "timestral_28m_calendar"
    assert member.capabilities().supports_known_future is False


def _daily_request(count=60):
    origin = datetime(2026, 11, 30, tzinfo=UTC)
    observations = tuple(
        Observation(
            series_id="sales",
            event_time=origin - timedelta(days=count - index - 1),
            available_at=origin - timedelta(days=count - index - 1),
            revision="v1",
            value=50.0 + index % 7,
            unit="count",
        )
        for index in range(count)
    )
    return ForecastRequest(
        snapshot=Snapshot(
            snapshot_id="daily",
            as_of=origin,
            observations=observations,
            assumptions=(),
        ),
        horizon=1,
        frequency="1d",
        known_future=None,
        options={},
    )


def _options(**overrides):
    values = {
        "members": ["timestral_28m", "ets"],
        "max_training_origins": 20,
        "strategy": "stacking",
        "weight_scope": "global",
    }
    values.update(overrides)
    return values


class _Member:
    def __init__(self, provider_id, bias):
        self.provider_id = provider_id
        self.bias = bias

    def capabilities(self):
        return Capabilities(
            provider_id=self.provider_id,
            provider_revision="fixture-v1",
            representations=("point", "marginal_quantiles"),
            supports_known_future=False,
        )

    def forecast(self, request):
        history = [
            float(row.value)
            for row in request.snapshot.observations
            if row.series_id == "sales"
        ]
        centre = history[-1] + self.bias
        timestamps = tuple(
            request.snapshot.as_of + timedelta(days=step + 1)
            for step in range(request.horizon)
        )
        return ForecastResult(
            provider_id=self.provider_id,
            provider_revision="fixture-v1",
            series_ids=("sales",),
            timestamps=timestamps,
            units=("count",),
            point=((centre,) * request.horizon,),
            quantiles={
                "0.1": ((centre - 2.0,) * request.horizon,),
                "0.5": ((centre,) * request.horizon,),
                "0.9": ((centre + 2.0,) * request.horizon,),
            },
            paths=None,
            sample_group_id=None,
            assumptions=(),
        )


def _decision(result):
    return next(
        item
        for item in result.assumptions
        if item.startswith("pipeline_auto_selection=")
    )


def _names_in_scores(decision):
    scores = next(
        part for part in decision.split("; ") if part.startswith("candidate_scores=")
    )
    return {
        item.split(":", 1)[0]
        for item in scores.removeprefix("candidate_scores=").split(",")
    }


def test_calendar_covariates_off_adds_no_calendar_candidate(monkeypatch):
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", "1")
    monkeypatch.delenv(
        "FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED", raising=False
    )
    provider = ForecastPipelineProvider(
        {"timestral_28m": _Member("timestral_28m", 0.2), "ets": _Member("ets", 0.5)}
    )

    result = provider.forecast(
        _daily_request().model_copy(update={"options": _options()})
    )

    assert not any(
        name.endswith("_calendar") for name in _names_in_scores(_decision(result))
    )


def test_calendar_covariates_auto_scores_the_calendar_candidate(monkeypatch):
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", "1")
    monkeypatch.delenv(
        "FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED", raising=False
    )
    provider = ForecastPipelineProvider(
        {"timestral_28m": _Member("timestral_28m", 0.2), "ets": _Member("ets", 0.5)}
    )
    request = _daily_request().model_copy(
        update={"options": _options(calendar_covariates="auto", holiday_calendar="FR")}
    )

    result = provider.forecast(request)

    assert "timestral_28m_calendar" in _names_in_scores(_decision(result))


def test_unknown_calendar_covariate_mode_is_rejected():
    provider = ForecastPipelineProvider(
        {"timestral_28m": _Member("timestral_28m", 0.2)}
    )
    request = _daily_request().model_copy(
        update={"options": _options(calendar_covariates="llm")}
    )

    with pytest.raises(DomainError):
        provider.forecast(request)
