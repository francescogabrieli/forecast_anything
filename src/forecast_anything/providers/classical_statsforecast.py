"""Lazy StatsForecast adapters for seasonal classical provider contracts."""

import warnings
from typing import Any

import numpy as np


def seasonal_strength(values: np.ndarray, period: int) -> float:
    """Estimate additive seasonal strength after removing a linear trend."""
    if period < 2 or len(values) < 3 * period:
        return 0.0
    indexes = np.arange(len(values), dtype=np.float64)
    centered = indexes - indexes.mean()
    slope = float(np.dot(centered, values - values.mean()) / np.dot(centered, centered))
    detrended = values - (values.mean() + slope * centered)
    template = np.asarray(
        [detrended[offset::period].mean() for offset in range(period)],
        dtype=np.float64,
    )
    template -= template.mean()
    total = float(np.var(detrended))
    if total <= np.finfo(np.float64).eps:
        return 0.0
    return min(1.0, float(np.var(np.resize(template, len(values))) / total))


def _ets(values: np.ndarray, horizon: int, period: int) -> np.ndarray:
    from statsforecast.models import AutoETS

    model = AutoETS(
        season_length=period,
        model="AZA" if period > 1 else "AZN",
        damped=True,
    )
    return np.asarray(model.forecast(values, h=horizon)["mean"], dtype=np.float64)


def _theta(values: np.ndarray, horizon: int, period: int) -> np.ndarray:
    from statsforecast.models import Theta

    selected_period = period if seasonal_strength(values, period) >= 0.1 else 1
    model = Theta(
        season_length=selected_period,
        decomposition_type="additive",
    )
    return np.asarray(model.forecast(values, h=horizon)["mean"], dtype=np.float64)


def _autoarima(values: np.ndarray, horizon: int, period: int) -> np.ndarray:
    from statsforecast.models import AutoARIMA

    long_season = period > 24
    # The statsforecast stub says bool, but the runtime takes an int window.
    truncate: Any = 12 * period if long_season else None
    model = AutoARIMA(
        max_p=3,
        max_q=3,
        max_P=1,
        max_Q=1,
        max_order=5,
        ic="aicc",
        seasonal=period > 1,
        stepwise=True,
        nmodels=20 if long_season else 40,
        approximation=True,
        method="CSS" if long_season else None,
        seasonal_test="ocsb" if long_season else "seas",
        truncate=truncate,
        season_length=period,
    )
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=r"possible convergence problem: minimize gave code \d+",
            category=UserWarning,
        )
        warnings.filterwarnings(
            "ignore",
            message=(
                r"Significance levels other than 5% are not currently supported "
                r"by test='ocsb'"
            ),
            category=UserWarning,
        )
        forecast = model.forecast(values, h=horizon)["mean"]
    return np.asarray(forecast, dtype=np.float64)


def forecast(
    model_name: str, values: np.ndarray, horizon: int, period: int
) -> np.ndarray:
    """Fit one deterministic StatsForecast reference for the requested period."""
    if model_name == "ets":
        return _ets(values, horizon, period)
    if model_name == "theta":
        return _theta(values, horizon, period)
    if model_name == "autoarima":
        return _autoarima(values, horizon, period)
    raise ValueError(f"unsupported StatsForecast model: {model_name}")
