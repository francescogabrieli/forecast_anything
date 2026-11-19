import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.conformal import ANCHORS, quantile_crps

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_pipeline_calibration import calibrate_pipeline_forecasts


def _row(index: int, split: str, *, series_count: int = 2) -> dict:
    origin = datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index * 2)
    target = origin + timedelta(days=1)
    series_ids = ("small", "large")[:series_count]
    scales = (1.0, 10_000.0)[:series_count]
    points = tuple((0.0,) for _ in series_ids)
    quantiles = {
        str(level): tuple(((level - 0.5) * 20.0,) for _ in scales) for level in ANCHORS
    }
    forecast = ForecastResult(
        provider_id="ensemble_timestral_28m",
        provider_revision="fixture-v1",
        series_ids=series_ids,
        timestamps=(target,),
        units=("count",) * len(series_ids),
        point=points,
        quantiles=quantiles,
        paths=None,
        sample_group_id=None,
        assumptions=("synthetic scale fixture",),
    )
    actual = tuple((0.0,) for _ in series_ids)
    if series_count == 2:
        actual = (actual[0], (50_000.0,))
    return {
        "dataset": "scale_fixture",
        "domain": "scale_fixture",
        "horizon": 1,
        "split": split,
        "origin": origin.isoformat(),
        "series_ids": list(series_ids),
        "actual": [list(row) for row in actual],
        "actual_available_at": [[target.isoformat()] for _ in series_ids],
        "series_context": {
            series_id: {"history_scale": scale}
            for series_id, scale in zip(series_ids, scales, strict=True)
        },
        "derived_forecasts": {
            "pipeline_timestral_28m_residual": forecast.model_dump(mode="json"),
            "pipeline_timestral_123m_residual": forecast.model_dump(mode="json"),
        },
    }


def _small_crps(forecast: dict) -> float:
    result = ForecastResult.model_validate(forecast)
    levels = tuple(float(level) for level in result.quantiles)
    values = [result.quantiles[str(level)][0][0] for level in levels]
    return float(quantile_crps(levels, np.asarray(values), 0.0))


def test_calibration_histories_are_per_series_and_scale_safe():
    rows = [_row(index, "exploration") for index in range(12)]
    rows.append(_row(12, "selection"))
    raw = rows[-1]["derived_forecasts"]["pipeline_timestral_28m_residual"]

    calibrate_pipeline_forecasts(rows)

    calibrated = rows[-1]["derived_forecasts"]["pipeline_timestral_28m_calibrated"]
    assert _small_crps(calibrated) <= 1.1 * _small_crps(raw)


def test_insufficient_development_returns_unmodified_quantiles():
    rows = [_row(index, "exploration") for index in range(3)]
    rows.append(_row(3, "selection"))
    raw = rows[-1]["derived_forecasts"]["pipeline_timestral_28m_residual"]

    tuning = calibrate_pipeline_forecasts(rows)

    assert tuning["pipeline_timestral_28m_calibrated:scale_fixture:1"]["status"] == (
        "fixed_insufficient_development"
    )
    calibrated = rows[-1]["derived_forecasts"]["pipeline_timestral_28m_calibrated"]
    assert calibrated["quantiles"] == raw["quantiles"]
