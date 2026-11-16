from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.contracts import ForecastResult
from forecast_anything.providers.ensemble import combine_forecasts
from forecast_anything.providers.ensemble_weights import simplex_stacking_weights

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)


def test_simplex_stacking_is_deterministic_and_shrinks_toward_uniform():
    predictions = np.asarray([[0.0, 10.0], [0.0, 8.0]])
    actuals = np.asarray([0.0, 0.0])

    sparse = simplex_stacking_weights(predictions, actuals, shrinkage=2.0)
    supported = simplex_stacking_weights(predictions, actuals, shrinkage=0.01)
    repeated = simplex_stacking_weights(predictions, actuals, shrinkage=2.0)

    assert sparse == pytest.approx(repeated)
    assert np.isfinite(sparse).all()
    assert (sparse >= 0).all()
    assert sparse.sum() == pytest.approx(1.0)
    assert abs(sparse[0] - 0.5) < abs(supported[0] - 0.5)


def _forecast(provider, series_ids, points):
    return ForecastResult(
        provider_id=provider,
        provider_revision="fixture-v1",
        series_ids=tuple(series_ids),
        timestamps=(ORIGIN + timedelta(days=1),),
        units=("count",) * len(series_ids),
        point=tuple((float(value),) for value in points),
        quantiles=None,
        paths=None,
        sample_group_id=None,
        assumptions=("synthetic fixture",),
    )


def _example(series_ids, predictions, actual):
    return {
        "series_ids": list(series_ids),
        "predictions": {
            name: [[float(value)] for value in values]
            for name, values in predictions.items()
        },
        "actual": [[float(value)] for value in actual],
    }


def test_error_weighted_weights_shrink_toward_equal_with_fewer_examples():
    forecasts = {
        "a": _forecast("a", ("one",), (10.0,)),
        "b": _forecast("b", ("one",), (0.0,)),
    }
    one = [_example(("one",), {"a": (0,), "b": (10,)}, (0,))]
    many = one * 30

    sparse = combine_forecasts(
        forecasts, strategy="error_weighted", training_examples=one
    )
    supported = combine_forecasts(
        forecasts, strategy="error_weighted", training_examples=many
    )

    assert abs(sparse.point[0][0] - 5.0) < abs(supported.point[0][0] - 5.0)


def test_global_scope_shares_weights_across_series_for_the_same_lead():
    forecasts = {
        "a": _forecast("a", ("left", "right"), (0.0, 10.0)),
        "b": _forecast("b", ("left", "right"), (10.0, 0.0)),
    }
    example = _example(("left", "right"), {"a": (0, 10), "b": (10, 0)}, (0, 0))

    pooled = combine_forecasts(
        forecasts,
        strategy="error_weighted",
        training_examples=[example] * 8,
        weight_scope="global",
    )
    per_series = combine_forecasts(
        forecasts,
        strategy="error_weighted",
        training_examples=[example] * 8,
        weight_scope="series",
    )

    assert tuple(row[0] for row in pooled.point) == pytest.approx((5.0, 5.0))
    assert tuple(row[0] for row in per_series.point) == pytest.approx((1.0, 1.0))
