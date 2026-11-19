import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.residual_features import build_residual_features

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_pipeline import build_ablation
from benchmarks.phase1b_pipeline_fit import _development_gate, _prior_residuals
from forecast_anything.evaluation.residual_correction import TrainingWindow

QUANTILE_LEVELS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)
BASE = (
    "seasonal_naive",
    "ets",
    "theta",
    "autoarima",
    "timestral_28m",
    "timestral_123m",
)


def _artifact(index, split):
    origin = datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index * 7)
    target = origin + timedelta(days=1)
    actual = 100.0 + index
    forecasts = {}
    for provider_index, provider in enumerate(BASE):
        point = actual - 1.0 - provider_index * 0.1
        quantiles = None
        if provider.startswith("timestral"):
            quantiles = {
                str(level): ((point + (level - 0.5) * 20.0,),)
                for level in QUANTILE_LEVELS
            }
        forecast = ForecastResult(
            provider_id=provider,
            provider_revision="fixture-v1",
            series_ids=("series",),
            timestamps=(target,),
            units=("count",),
            point=((point,),),
            quantiles=quantiles,
            paths=None,
            sample_group_id=None,
            assumptions=("synthetic fixture",),
        )
        forecasts[provider] = forecast.model_dump(mode="json")
    recent_history = [
        {
            "event_time": (origin - timedelta(days=27 - lag)).isoformat(),
            "available_at": (origin - timedelta(days=27 - lag)).isoformat(),
            "value": 73.0 + lag,
            "unit": "count",
        }
        for lag in range(28)
    ]
    return {
        "dataset": "tiny",
        "domain": "tiny",
        "split": split,
        "origin": origin.isoformat(),
        "target_times": [target.isoformat()],
        "series_ids": ["series"],
        "horizon": 1,
        "period": 7,
        "stride": 7,
        "frequency": "1d",
        "actual": [[actual]],
        "actual_available_at": [[target.isoformat()]],
        "series_context": {
            "series": {"history_scale": 1.0, "recent_history": recent_history}
        },
        "known_future": {},
        "forecasts": forecasts,
    }


def test_multi_series_ablation_composes_residual_and_calibrated_forecasts():
    rows = [_artifact(index, "exploration") for index in range(20)] + [
        _artifact(index, "selection") for index in range(20, 23)
    ]

    report = build_ablation(rows)

    providers = {row["provider"] for row in report["origin_scores"]}
    assert "seasonal_naive" in providers
    assert "ensemble_statistical" in providers
    assert "pipeline_timestral_28m_residual" in providers
    assert "pipeline_timestral_28m_calibrated" in providers
    assert "pipeline_auto" in providers
    assert (
        report["calibration_tuning"]["pipeline_timestral_28m_calibrated:tiny:1"][
            "status"
        ]
        == "development_tuned"
    )
    assert (
        "safety_gate"
        in report["residual_tuning"]["pipeline_timestral_28m_residual:tiny:1"]
    )
    assert all(row["split"] == "selection" for row in report["pipeline_forecasts"])
    calibrated = report["pipeline_forecasts"][0]["forecasts"][
        "pipeline_timestral_28m_calibrated"
    ]
    assert set(calibrated["quantiles"]) == {str(level) for level in QUANTILE_LEVELS}
    assert any(
        row["provider"] == "pipeline_auto" and row["split"] == "selection"
        for row in report["origin_scores"]
    )
    assert report["origin_counts"]


def test_matured_selection_residuals_are_available_to_later_selection_features():
    current = datetime(2026, 11, 30, tzinfo=UTC)
    prior_origin = current - timedelta(days=2)
    prior_target = current - timedelta(days=1)
    prior_forecast = ForecastResult(
        provider_id="ensemble_timestral_28m",
        provider_revision="fixture-v1",
        series_ids=("series",),
        timestamps=(prior_target,),
        units=("count",),
        point=((90.0,),),
        quantiles=None,
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )
    prior = {
        "dataset": "tiny",
        "domain": "tiny",
        "horizon": 1,
        "split": "selection",
        "origin": prior_origin.isoformat(),
        "actual": [[100.0]],
        "actual_available_at": [[current.isoformat()]],
        "derived_forecasts": {
            "ensemble_timestral_28m": prior_forecast.model_dump(mode="json")
        },
    }

    matured = _prior_residuals(
        [prior],
        {"domain": "tiny", "horizon": 1, "origin": current.isoformat()},
        "ensemble_timestral_28m",
    )
    immature_prior = {
        **prior,
        "actual_available_at": [[(current + timedelta(days=1)).isoformat()]],
    }
    immature = _prior_residuals(
        [immature_prior],
        {"domain": "tiny", "horizon": 1, "origin": current.isoformat()},
        "ensemble_timestral_28m",
    )
    kwargs = {
        "history": (),
        "series_id": "series",
        "origin": current,
        "target": current + timedelta(days=1),
        "step": timedelta(days=1),
        "series_scale": 10.0,
        "horizon": 1,
    }

    matured_features = build_residual_features(residuals=matured, **kwargs)
    immature_features = build_residual_features(residuals=immature, **kwargs)

    assert matured_features[21] == 1.0
    assert immature_features[21] == 0.0


def _gate_windows(assessment_errors):
    start = datetime(2026, 11, 1, tzinfo=UTC)
    errors = [10.0] * 5 + list(assessment_errors)
    return [
        TrainingWindow(
            "exploration",
            start + timedelta(days=2 * index),
            start + timedelta(days=2 * index + 1),
            ((0.0,),),
            (error,),
            scales=(10.0,),
        )
        for index, error in enumerate(errors)
    ]


def test_residual_gate_requires_five_matured_origins_and_sixty_percent_wins():
    windows = _gate_windows((10.0, 10.0, 10.0, 10.0, 0.0))
    cutoff = windows[-1].available_at

    decision = _development_gate(windows, 0.1, cutoff)

    assert decision["apply"] is True
    assert decision["origin_count"] == 5
    assert decision["improved_origins"] == 4
    assert decision["improvement_fraction"] == 0.8
    assert decision["mean_improvement"] > 0


def test_residual_gate_rejects_fewer_than_five_matured_origins():
    windows = _gate_windows((10.0, 10.0, 10.0, 10.0, 0.0))[-4:]
    cutoff = windows[-1].available_at

    decision = _development_gate(windows, 0.1, cutoff)

    assert decision["apply"] is False
    assert decision["reason"] == "insufficient_mature_development_origins"


def test_residual_gate_rejects_when_fewer_than_sixty_percent_origins_improve():
    windows = _gate_windows((10.0, 10.0, 0.0, 0.0, 0.0))
    cutoff = windows[-1].available_at

    decision = _development_gate(windows, 0.1, cutoff)

    assert decision["apply"] is False
    assert decision["improved_origins"] < 3
