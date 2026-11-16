from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.conformal import ANCHORS, CalibrationCell
from forecast_anything.evaluation.residual_correction import (
    RidgeCorrection,
    correct_forecast,
)
from forecast_anything.providers.pipeline_calibration import calibrate_forecast

ORIGIN = datetime(2026, 11, 30, tzinfo=UTC)


def _cell(index):
    origin = ORIGIN - timedelta(days=20 - index)
    target = origin + timedelta(days=1)
    values = np.asarray((-3, -2, -1, 0, 1, 2, 3), dtype=float)
    return CalibrationCell(
        split="exploration" if index < 10 else "selection",
        origin=origin,
        target=target,
        available_at=target,
        quantiles=values,
        actual=float(index % 3 - 1),
    ), values


@pytest.mark.parametrize("method", ["aci", "cqr"])
def test_calibration_uses_the_residual_corrected_pipeline_distribution(method):
    forecast = ForecastResult(
        provider_id="pipeline",
        provider_revision="pipeline-v1",
        series_ids=("sales",),
        timestamps=(ORIGIN + timedelta(days=1),),
        units=("count",),
        point=((0.0,),),
        quantiles={
            str(level): ((float(value),),)
            for level, value in zip(ANCHORS, (-3, -2, -1, 0, 1, 2, 3), strict=True)
        },
        paths=None,
        sample_group_id=None,
        assumptions=("base",),
    )
    ridge = RidgeCorrection(
        np.asarray([0.0]), np.asarray([1.0]), np.asarray([0.0]), 2.0
    )
    corrected = correct_forecast(forecast, ridge, ((0.0,),))
    history = {(0, 0): [_cell(index) for index in range(12)]}

    result = calibrate_forecast(
        corrected, history, method=method, gamma=0.01, origin=ORIGIN
    )

    assert result.point == ((2.0,),)
    assert result.quantiles["0.5"] == result.point
    assert result.quantiles["0.05"][0][0] >= corrected.quantiles["0.05"][0][0]
