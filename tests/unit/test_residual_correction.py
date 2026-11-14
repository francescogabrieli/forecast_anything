from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.evaluation.residual_correction import (
    Covariate,
    Residual,
    TrainingWindow,
    as_of,
    fit_ridge,
    residual_features,
)

ORIGIN = datetime(2023, 1, 20, tzinfo=UTC)
DAY = timedelta(days=1)


def test_known_future_requires_availability_on_or_before_origin():
    target = ORIGIN + DAY
    assert as_of(Covariate(target, ORIGIN, (1.0,)), ORIGIN, target) == (1.0,)
    with pytest.raises(ValueError, match="unavailable"):
        as_of(Covariate(target, ORIGIN + DAY, (99.0,)), ORIGIN, target)
    with pytest.raises(ValueError, match="target"):
        as_of(Covariate(target + DAY, ORIGIN, (1.0,)), ORIGIN, target)


def test_residual_lags_and_rolling_use_only_matured_forecasts_for_same_series():
    old = Residual("sales", ORIGIN - 2 * DAY, ORIGIN - DAY, ORIGIN - DAY, 6.0)
    current = Residual("sales", ORIGIN - DAY, ORIGIN, ORIGIN, 10.0)
    late = Residual("sales", ORIGIN - DAY, ORIGIN, ORIGIN + DAY, 999.0)
    future = Residual("sales", ORIGIN, ORIGIN + DAY, ORIGIN + DAY, 999.0)
    other = Residual("other", ORIGIN - 7 * DAY, ORIGIN - 6 * DAY, ORIGIN, 999.0)
    clean = residual_features(
        [old, current], series_id="sales", origin=ORIGIN, step=DAY
    )
    assert clean == pytest.approx((10, 0, 0, 8, 2, 8, 2, 2 / 7, 2 / 28))
    assert (
        residual_features(
            [other, late, future, old, current],
            series_id="sales",
            origin=ORIGIN,
            step=DAY,
        )
        == clean
    )


def test_ridge_fit_excludes_validation_and_immature_development_at_cutoff():
    fit_origin = ORIGIN - 2 * DAY
    eligible = TrainingWindow(
        "exploration", fit_origin, ORIGIN, ((1.0,), (2.0,)), (1.0, 3.0)
    )
    validation = TrainingWindow(
        "selection", fit_origin, ORIGIN, ((999.0,), (999.0,)), (999.0, 999.0)
    )
    late = TrainingWindow(
        "exploration", ORIGIN - DAY, ORIGIN + DAY, ((999.0,),), (999.0,)
    )
    probe = ((1.0,), (2.0,))
    expected = fit_ridge([eligible], cutoff=ORIGIN, alpha=0.1).predict(probe)
    assert expected == pytest.approx((12 / 11, 32 / 11))
    np.testing.assert_array_equal(
        fit_ridge([late, validation, eligible], cutoff=ORIGIN, alpha=0.1).predict(
            probe
        ),
        expected,
    )


def test_ridge_has_no_fit_when_all_labels_are_after_the_cutoff():
    late = TrainingWindow("exploration", ORIGIN, ORIGIN + DAY, ((1.0,),), (1.0,))
    with pytest.raises(ValueError, match="development"):
        fit_ridge([late], cutoff=ORIGIN, alpha=0.1)
