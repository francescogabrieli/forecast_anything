from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.contracts import ForecastResult, Observation
from forecast_anything.evaluation.residual_correction import (
    Residual,
    RidgeCorrection,
    TrainingWindow,
    correct_forecast,
    fit_ridge,
)
from forecast_anything.evaluation.residual_features import (
    build_residual_feature_grid,
    build_residual_features,
    seasonal_naive_scale,
)

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def _history(series_id, multiplier):
    return tuple(
        Observation(
            series_id=series_id,
            event_time=ORIGIN - lag * DAY,
            available_at=ORIGIN - lag * DAY,
            revision="synthetic-v1",
            value=float((100 - lag * 2) * multiplier),
            unit="count",
        )
        for lag in range(1, 29)
    )


def test_residual_features_are_scale_invariant_and_include_normalized_lead():
    residuals = (
        Residual("small", ORIGIN - 2 * DAY, ORIGIN - DAY, ORIGIN, 50.0),
        Residual("large", ORIGIN - 2 * DAY, ORIGIN - DAY, ORIGIN, 50_000.0),
    )
    small = build_residual_features(
        _history("small", 1),
        series_id="small",
        origin=ORIGIN,
        target=ORIGIN + 2 * DAY,
        step=DAY,
        residuals=residuals,
        series_scale=50.0,
        horizon=4,
    )
    large = build_residual_features(
        _history("large", 1000),
        series_id="large",
        origin=ORIGIN,
        target=ORIGIN + 2 * DAY,
        step=DAY,
        residuals=residuals,
        series_scale=50_000.0,
        horizon=4,
    )

    assert small == pytest.approx(large)
    assert small[-1] == pytest.approx(0.5)


def test_grid_features_match_cell_features_and_share_scale_normalization():
    history = _history("small", 1)
    targets = (ORIGIN + DAY, ORIGIN + 2 * DAY)
    common = {
        "series_id": "small",
        "origin": ORIGIN,
        "step": DAY,
        "series_scale": 50.0,
        "horizon": 2,
    }

    grid = build_residual_feature_grid(history, targets=targets, residuals=(), **common)
    individual = tuple(
        build_residual_features(history, target=target, residuals=(), **common)
        for target in targets
    )

    assert grid == individual


def test_large_scale_series_does_not_dominate_normalized_ridge_fit():
    small = TrainingWindow(
        "exploration",
        ORIGIN - 2 * DAY,
        ORIGIN,
        ((0.0,), (1.0,)),
        (50.0, 150.0),
        scales=(50.0, 50.0),
    )
    large = TrainingWindow(
        "exploration",
        ORIGIN - DAY,
        ORIGIN,
        ((0.0,), (1.0,)),
        (50_000.0, 150_000.0),
        scales=(50_000.0, 50_000.0),
    )

    small_fit = fit_ridge([small], cutoff=ORIGIN, alpha=0.1)
    pooled_fit = fit_ridge([small, large], cutoff=ORIGIN, alpha=0.1)
    np.testing.assert_allclose(
        pooled_fit.predict(((0.0,), (1.0,))),
        small_fit.predict(((0.0,), (1.0,))),
    )


def test_normalized_correction_is_rescaled_for_points_and_marginal_quantiles():
    forecast = ForecastResult(
        provider_id="ensemble",
        provider_revision="v1",
        series_ids=("small",),
        timestamps=(ORIGIN + DAY,),
        units=("count",),
        point=((15.0,),),
        quantiles={"0.1": ((10.0,),), "0.9": ((20.0,),)},
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )
    correction = RidgeCorrection(
        center=np.asarray([0.0]),
        scale=np.asarray([1.0]),
        coefficients=np.asarray([0.0]),
        intercept=2.0,
    )

    corrected = correct_forecast(forecast, correction, ((0.0,),), (50.0,))

    assert corrected.point == ((115.0,),)
    assert corrected.quantiles == {"0.1": ((110.0,),), "0.9": ((120.0,),)}


def test_seasonal_naive_scale_uses_only_the_mature_contiguous_history():
    history = (
        *(
            Observation(
                series_id="small",
                event_time=ORIGIN - index * DAY,
                available_at=ORIGIN - index * DAY,
                revision="synthetic-v1",
                value=float(100 - 2 * index),
                unit="count",
            )
            for index in range(4)
        ),
        Observation(
            series_id="small",
            event_time=ORIGIN + DAY,
            available_at=ORIGIN + 2 * DAY,
            revision="synthetic-v1",
            value=999_999.0,
            unit="count",
        ),
    )

    scale = seasonal_naive_scale(
        history,
        series_id="small",
        origin=ORIGIN,
        step=DAY,
        period=1,
    )

    assert scale == 2.0
