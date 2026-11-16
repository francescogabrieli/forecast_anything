from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.residual_correction import (
    RidgeCorrection,
    correct_forecast,
)

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)


def _correction(offset=2.0):
    return RidgeCorrection(
        center=np.asarray([0.0]),
        scale=np.asarray([1.0]),
        coefficients=np.asarray([0.0]),
        intercept=offset,
    )


def _forecast(quantiles):
    return ForecastResult(
        provider_id="fixture",
        provider_revision="fixture-v1",
        series_ids=("a", "b"),
        timestamps=(ORIGIN + timedelta(days=1), ORIGIN + timedelta(days=2)),
        units=("count", "count"),
        point=((10.0, 20.0), (30.0, 40.0)),
        quantiles=quantiles,
        paths=None,
        sample_group_id=None,
        assumptions=("synthetic",),
    )


def test_correction_shifts_point_and_every_marginal_quantile():
    forecast = _forecast(
        {
            "0.1": ((8.0, 18.0), (28.0, 38.0)),
            "0.5": ((10.0, 20.0), (30.0, 40.0)),
            "0.9": ((12.0, 22.0), (32.0, 42.0)),
        }
    )

    result = correct_forecast(forecast, _correction(), ((0.0,),) * 4)

    assert result.point == ((12.0, 22.0), (32.0, 42.0))
    assert result.quantiles["0.1"] == ((10.0, 20.0), (30.0, 40.0))
    assert result.quantiles["0.5"] == result.point
    assert result.quantiles["0.9"] == ((14.0, 24.0), (34.0, 44.0))


def test_correction_repairs_crossed_quantiles_and_checks_feature_alignment():
    crossed = _forecast(
        {
            "0.1": ((12.0, 18.0), (28.0, 38.0)),
            "0.5": ((10.0, 20.0), (30.0, 40.0)),
            "0.9": ((14.0, 22.0), (32.0, 42.0)),
        }
    )

    result = correct_forecast(crossed, _correction(), ((0.0,),) * 4)

    assert result.quantiles["0.1"][0][0] <= result.quantiles["0.5"][0][0]
    assert result.quantiles["0.5"][0][0] <= result.quantiles["0.9"][0][0]
    with pytest.raises(ValueError, match="align"):
        correct_forecast(crossed, _correction(), ((0.0,),))


def test_point_only_forecast_stays_point_only():
    result = correct_forecast(_forecast(None), _correction(-1.0), ((0.0,),) * 4)

    assert result.point == ((9.0, 19.0), (29.0, 39.0))
    assert result.quantiles is None
