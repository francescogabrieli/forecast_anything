from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.contracts import DomainError, ForecastRequest, Observation
from forecast_anything.providers.classical import (
    AutoARIMAProvider,
    ETSProvider,
    ThetaProvider,
)
from forecast_anything.temporal import freeze

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)


def _request(values, *, horizon=4, known_future=None):
    observations = tuple(
        Observation(
            series_id="series",
            event_time=ORIGIN - timedelta(days=len(values) - index),
            available_at=ORIGIN,
            revision="1",
            value=value,
            unit="count",
        )
        for index, value in enumerate(values)
    )
    return ForecastRequest(
        snapshot=freeze(observations, ORIGIN),
        horizon=horizon,
        frequency="1d",
        known_future=known_future,
    )


@pytest.mark.parametrize(
    "provider_type",
    (ETSProvider, ThetaProvider, AutoARIMAProvider),
)
def test_classical_provider_emits_finite_point_forecast(provider_type):
    pytest.importorskip("statsforecast")
    provider = provider_type()
    result = provider.forecast(_request(tuple(20 + i * 0.5 for i in range(24))))

    assert result.provider_id == provider.capabilities().provider_id
    assert result.provider_revision == provider.capabilities().provider_revision
    assert result.series_ids == ("series",)
    assert len(result.point[0]) == 4
    assert all(value > 0 for value in result.point[0])
    assert result.quantiles is None and result.paths is None
    assert result.timestamps[0] == ORIGIN


def test_ets_level_forecast_preserves_a_constant_series():
    pytest.importorskip("statsforecast")
    result = ETSProvider().forecast(_request((7.0,) * 12, horizon=3))
    assert result.point == ((7.0, 7.0, 7.0),)
    assert "AutoETS" in result.assumptions[-1]


def test_autoarima_order_search_is_reproducible():
    pytest.importorskip("statsforecast")
    values = tuple(20 + 0.25 * i + (i % 4) for i in range(36))
    provider = AutoARIMAProvider()
    first = provider.forecast(_request(values))
    second = provider.forecast(_request(values))

    assert first.point == second.point
    assert "AICc" in first.assumptions[-1]
    assert first.provider_revision == "autoarima-seasonal-aicc-ocsb-bounded-css-v6"


@pytest.mark.parametrize(
    "provider_type", (ETSProvider, ThetaProvider, AutoARIMAProvider)
)
def test_classical_providers_reject_missing_history(provider_type):
    with pytest.raises(DomainError, match="missing_observation"):
        provider_type().forecast(_request((1.0, None, 3.0)))


def test_seasonal_naive_needs_only_the_last_season_observed():
    from forecast_anything.providers.baseline import SeasonalNaiveProvider

    provider = SeasonalNaiveProvider(2)
    result = provider.forecast(_request((1.0, None, 3.0, 4.0, 5.0), horizon=3))
    assert result.point == ((4.0, 5.0, 4.0),)
    # A gap in the last season takes the same position one period back.
    result = provider.forecast(_request((1.0, 2.0, 3.0, None, 5.0), horizon=3))
    assert result.point == ((2.0, 5.0, 2.0),)
    assert "missing_day_fallback" in result.assumptions[-1]
