"""Provider option checks: one rule shared by backtest submission and forecasting."""

from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.contracts import DomainError, ForecastRequest, Observation
from forecast_anything.providers.baseline import SeasonalNaiveProvider
from forecast_anything.providers.classical import (
    AutoARIMAProvider,
    ETSProvider,
    ThetaProvider,
)
from forecast_anything.providers.ensemble import EnsembleProvider
from forecast_anything.providers.timestral import TimestralProvider
from forecast_anything.temporal import freeze

START = datetime(2026, 1, 1, tzinfo=UTC)


def request(options):
    observation = Observation(
        series_id="sales",
        event_time=START,
        available_at=START,
        revision="a",
        value=1.0,
        unit="count",
    )
    return ForecastRequest(
        snapshot=freeze((observation,), START + timedelta(days=1)),
        horizon=1,
        frequency="1d",
        known_future=None,
        options=options,
    )


PROVIDERS = [
    SeasonalNaiveProvider(1),
    ETSProvider(),
    ThetaProvider(),
    AutoARIMAProvider(),
    EnsembleProvider({"seasonal_naive": SeasonalNaiveProvider(1)}),
    TimestralProvider("checkpoint", "revision", "code"),
]


@pytest.mark.parametrize("provider", PROVIDERS, ids=lambda item: type(item).__name__)
def test_unknown_option_fails_identically_at_submission_and_in_a_forecast(provider):
    options = {"interval_level": 0.8}
    with pytest.raises(DomainError) as submitted:
        provider.validate_options(options)
    with pytest.raises(DomainError) as forecast:
        provider.forecast(request(options))
    assert submitted.value.code == forecast.value.code == "unsupported_options"
    assert submitted.value.details == forecast.value.details
    assert submitted.value.details == {"options": ["interval_level"]}


@pytest.mark.parametrize(
    "provider,options",
    [
        (SeasonalNaiveProvider(1), {"period": 2}),
        (ETSProvider(), {"period": 2}),
        (ThetaProvider(), {"period": 2}),
        (AutoARIMAProvider(), {"period": 2}),
        (
            EnsembleProvider({"seasonal_naive": SeasonalNaiveProvider(1)}),
            {"strategy": "mean"},
        ),
    ],
)
def test_documented_options_pass_validation(provider, options):
    assert provider.validate_options(options) is None


def test_timestral_accepts_no_options_at_all():
    provider = TimestralProvider("checkpoint", "revision", "code")
    assert provider.validate_options({}) is None
    with pytest.raises(DomainError) as error:
        provider.validate_options({"period": 2})
    assert error.value.details == {"options": ["period"]}
