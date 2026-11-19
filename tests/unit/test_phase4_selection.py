import copy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from forecast_anything.contracts import ForecastResult

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_pipeline import build_ablation
from benchmarks.phase4_report import phase4_report

BASE = (
    "seasonal_naive",
    "ets",
    "theta",
    "autoarima",
    "timestral_28m",
    "timestral_123m",
)
LEVELS = (0.1, 0.5, 0.9)


def _artifact(index, split):
    origin = datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index * 7)
    target = origin + timedelta(days=1)
    actual = 100.0 + index
    forecasts = {}
    for position, provider in enumerate(BASE):
        point = actual - 1.0 - position * 0.1
        quantiles = None
        if provider.startswith("timestral"):
            quantiles = {
                str(level): ((point + (level - 0.5) * 20.0,),) for level in LEVELS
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


def _rows():
    return [_artifact(index, "exploration") for index in range(20)] + [
        _artifact(index, "selection") for index in range(20, 23)
    ]


def test_benchmark_choice_does_not_change_when_selection_actuals_change():
    original_rows = _rows()
    shifted_rows = copy.deepcopy(original_rows)
    for row in shifted_rows:
        if row["split"] == "selection":
            row["actual"] = [
                [value + 25.0 for value in series] for series in row["actual"]
            ]

    original = build_ablation(copy.deepcopy(original_rows))["auto_selection"]
    shifted = build_ablation(shifted_rows)["auto_selection"]

    assert {key: value["selected"] for key, value in original.items()} == {
        key: value["selected"] for key, value in shifted.items()
    }
    assert {key: value["candidates"] for key, value in original.items()} == {
        key: value["candidates"] for key, value in shifted.items()
    }


def test_phase4_report_has_zero_holdout_rows_and_flags_any_leak():
    rows = _rows()
    report = build_ablation(copy.deepcopy(rows))

    clean = phase4_report(
        report["origin_scores"],
        report["summary"],
        report["comparisons"],
        report["auto_selection"],
        rows,
    )
    leaked_rows = [*rows, {**rows[0], "split": "final"}]
    leaked = phase4_report(
        report["origin_scores"],
        report["summary"],
        report["comparisons"],
        report["auto_selection"],
        leaked_rows,
    )

    assert clean["holdout_forecasts"] == 0
    assert clean["holdout_score_rows"] == 0
    assert clean["acceptance"]["holdout_forecasts_and_score_rows_are_zero"]["passed"]
    assert leaked["holdout_forecasts"] == 1
    assert not leaked["acceptance"]["holdout_forecasts_and_score_rows_are_zero"][
        "passed"
    ]
