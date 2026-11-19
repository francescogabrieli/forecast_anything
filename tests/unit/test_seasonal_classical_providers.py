import warnings
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.contracts import DomainError, ForecastRequest, Observation
from forecast_anything.providers import classical_statsforecast
from forecast_anything.providers.classical import (
    AutoARIMAProvider,
    ETSProvider,
    ThetaProvider,
)
from forecast_anything.temporal import freeze

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)
PERIOD = 7
HISTORY_SIZE = 280
HORIZON = 14


def _values(indexes):
    indexes = np.asarray(indexes, dtype=np.float64)
    return 50 + 0.04 * indexes + 12 * np.sin(2 * np.pi * indexes / PERIOD)


def _request(values, period):
    observations = tuple(
        Observation(
            series_id="series",
            event_time=ORIGIN - timedelta(days=len(values) - index),
            available_at=ORIGIN,
            revision="1",
            value=float(value),
            unit="count",
        )
        for index, value in enumerate(values)
    )
    return ForecastRequest(
        snapshot=freeze(observations, ORIGIN),
        horizon=HORIZON,
        frequency="1d",
        known_future=None,
        options={"period": period},
    )


@pytest.mark.parametrize(
    "provider_type", (ETSProvider, ThetaProvider, AutoARIMAProvider)
)
def test_seasonal_models_beat_their_nonseasonal_mode_on_weekly_trend(provider_type):
    pytest.importorskip("statsforecast")
    history = _values(np.arange(HISTORY_SIZE))
    target = _values(np.arange(HISTORY_SIZE, HISTORY_SIZE + HORIZON))
    provider = provider_type()

    nonseasonal = provider.forecast(_request(history, period=1)).point[0]
    seasonal = provider.forecast(_request(history, period=PERIOD)).point[0]

    assert np.mean(np.abs(np.asarray(seasonal) - target)) < np.mean(
        np.abs(np.asarray(nonseasonal) - target)
    )


def test_theta_seasonality_strength_ignores_a_linear_trend():
    values = 20 + 0.4 * np.arange(HISTORY_SIZE)

    assert classical_statsforecast.seasonal_strength(values, PERIOD) == 0.0


def test_autoarima_uses_approximate_aicc_search(monkeypatch):
    pytest.importorskip("statsforecast")
    from statsforecast import models

    selected = {}

    class FakeAutoARIMA:
        def __init__(self, **options):
            selected.update(options)

        def forecast(self, values, h):
            return {"mean": np.zeros(h)}

    monkeypatch.setattr(models, "AutoARIMA", FakeAutoARIMA)
    result = classical_statsforecast.forecast(
        "autoarima", np.arange(1000, dtype=np.float64), 8, PERIOD
    )

    assert result.shape == (8,)
    assert selected["approximation"] is True
    assert selected["ic"] == "aicc"


def test_autoarima_uses_css_refit_for_long_seasonal_periods(monkeypatch):
    pytest.importorskip("statsforecast")
    from statsforecast import models

    selected = {}

    class FakeAutoARIMA:
        def __init__(self, **options):
            selected.update(options)

        def forecast(self, values, h):
            return {"mean": np.zeros(h)}

    monkeypatch.setattr(models, "AutoARIMA", FakeAutoARIMA)
    result = classical_statsforecast.forecast(
        "autoarima", np.arange(20000, dtype=np.float64), 144, 144
    )

    assert result.shape == (144,)
    assert selected["method"] == "CSS"
    assert selected["nmodels"] == 20
    assert selected["truncate"] == 12 * 144
    assert selected["seasonal_test"] == "ocsb"


def test_autoarima_filters_only_known_search_warnings(monkeypatch):
    pytest.importorskip("statsforecast")
    from statsforecast import models

    class FakeAutoARIMA:
        def __init__(self, **_options):
            pass

        def forecast(self, _values, h):
            warnings.warn(
                "possible convergence problem: minimize gave code 2]",
                UserWarning,
                stacklevel=2,
            )
            warnings.warn(
                "Significance levels other than 5% are not currently supported "
                "by test='ocsb', defaulting to alpha = 0.05.",
                UserWarning,
                stacklevel=2,
            )
            warnings.warn("unrelated warning", UserWarning, stacklevel=2)
            return {"mean": np.zeros(h)}

    monkeypatch.setattr(models, "AutoARIMA", FakeAutoARIMA)
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        classical_statsforecast.forecast(
            "autoarima", np.arange(1000, dtype=np.float64), 8, 144
        )

    assert [str(item.message) for item in captured] == ["unrelated warning"]


@pytest.mark.parametrize(
    "provider_type", (ETSProvider, ThetaProvider, AutoARIMAProvider)
)
def test_seasonal_models_accept_two_complete_cycles(provider_type):
    pytest.importorskip("statsforecast")
    values = 100 + 0.5 * np.arange(24) + 10 * np.sin(2 * np.pi * np.arange(24) / 12)
    request = _request(values, period=12)

    result = provider_type().forecast(request)

    assert len(result.point[0]) == HORIZON


def test_seasonal_provider_reports_missing_optional_dependency(monkeypatch):
    def missing(*_args):
        raise ModuleNotFoundError("statsforecast")

    monkeypatch.setattr(classical_statsforecast, "forecast", missing)
    request = _request(_values(np.arange(HISTORY_SIZE)), period=PERIOD)

    with pytest.raises(DomainError) as error:
        ETSProvider().forecast(request)

    assert error.value.code == "statistical_dependency_missing"
    assert error.value.details == {"extra": "statistical"}


def test_seasonal_provider_rejects_invalid_period_before_model_loading():
    request = _request(_values(np.arange(HISTORY_SIZE)), period=0)

    with pytest.raises(DomainError, match="invalid_seasonal_period"):
        ETSProvider().forecast(request)


def test_seasonal_provider_revisions_are_distinct_from_phase0_versions():
    assert ETSProvider().capabilities().provider_revision == (
        "ets-auto-seasonal-aicc-damped-v2"
    )
    assert ThetaProvider().capabilities().provider_revision == (
        "theta-standard-classical-seasonality-test-v3"
    )
    assert AutoARIMAProvider().capabilities().provider_revision == (
        "autoarima-seasonal-aicc-ocsb-bounded-css-v6"
    )
