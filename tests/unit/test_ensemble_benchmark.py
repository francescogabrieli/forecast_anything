import csv
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from benchmarks.ensemble import (
    _holm_adjust,
    evaluate_ablation,
    prior_calibration_rows,
)
from forecast_anything.contracts import ForecastResult


def test_calibration_uses_only_prior_development_targets_available_at_origin():
    origin = datetime(2026, 1, 10, tzinfo=UTC)
    rows = [
        {
            "split": "exploration",
            "origin": (origin - timedelta(days=5)).isoformat(),
            "target_end": (origin - timedelta(days=1)).isoformat(),
            "tag": "available",
        },
        {
            "split": "exploration",
            "origin": (origin - timedelta(days=4)).isoformat(),
            "target_end": (origin + timedelta(days=1)).isoformat(),
            "tag": "target-not-yet-known",
        },
        {
            "split": "selection",
            "origin": (origin - timedelta(days=3)).isoformat(),
            "target_end": (origin - timedelta(days=2)).isoformat(),
            "tag": "validation",
        },
        {
            "split": "final",
            "origin": (origin - timedelta(days=2)).isoformat(),
            "target_end": (origin - timedelta(days=1)).isoformat(),
            "tag": "holdout",
        },
    ]

    selected = prior_calibration_rows(rows, origin, limit=10)

    assert [row["tag"] for row in selected] == ["available"]


def test_validation_calibration_never_uses_validation_rows():
    origin = datetime(2026, 2, 1, tzinfo=UTC)
    development = {
        "split": "exploration",
        "origin": (origin - timedelta(days=10)).isoformat(),
        "target_end": (origin - timedelta(days=1)).isoformat(),
        "tag": "development",
    }
    validation = {
        "split": "selection",
        "origin": (origin - timedelta(days=5)).isoformat(),
        "target_end": (origin - timedelta(days=1)).isoformat(),
        "tag": "validation",
    }

    selected = prior_calibration_rows([development, validation], origin, limit=10)

    assert [row["tag"] for row in selected] == ["development"]


def test_holm_adjustment_orders_by_p_value_and_preserves_input_order():
    assert _holm_adjust([0.04, 0.01, 0.03, None]) == [0.06, 0.03, 0.06, None]


def test_ablation_uses_a_matched_cohort_and_keeps_the_holdout_empty(tmp_path):
    source_run = tmp_path / "run"
    source_run.mkdir()
    output = tmp_path / "ablation"
    manifest = tmp_path / "manifest.yaml"
    split_file = tmp_path / "split.json"
    manifest.write_text(
        json.dumps({"version": 1, "datasets": {"synthetic": {"period": 1}}})
    )
    split_file.write_text(json.dumps({"split_sha256": "frozen-phase0-fixture"}))
    providers = ("baseline", "ets", "theta", "autoarima")
    report = {
        "score_splits": ["exploration", "selection"],
        "frozen_splits": {"split_sha256": "frozen-phase0-fixture"},
        "datasets": {
            "synthetic": {
                "domain": "fixture",
                "providers": {
                    provider: {
                        "splits": {
                            "final": {
                                "status": "reserved",
                                "origin_count": 0,
                                "count": 0,
                                "mae": None,
                                "mase": None,
                                "smape": None,
                                "wql": None,
                                "pinball": {},
                                "intervals": {},
                                "relative_mae": None,
                                "bootstrap_skill": None,
                                "diebold_mariano": None,
                            }
                        }
                    }
                    for provider in providers
                },
            }
        },
    }
    (source_run / "report.json").write_text(json.dumps(report))
    (source_run / "frozen_calendar.json").write_text(
        json.dumps({"synthetic": {"horizon": 1, "stride": 1}})
    )
    with (source_run / "origins.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("split", "status"))
        writer.writeheader()
        writer.writerow({"split": "final", "status": "reserved"})
    with (source_run / "origin_scores.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("split",))
        writer.writeheader()
    (source_run / "residuals.baseline.jsonl").write_text("")

    forecasts = []
    for partition, label, count in (("exploration", 0, 8), ("selection", 8, 4)):
        for index in range(count):
            origin = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(
                days=2 * (label + index)
            )
            target = origin + timedelta(days=1)
            actual = float(label + index + 10)
            offsets = {"baseline": 5.0, "ets": 2.0, "theta": 4.0, "autoarima": 6.0}
            for provider in providers:
                forecast = ForecastResult(
                    provider_id="seasonal_naive"
                    if provider == "baseline"
                    else provider,
                    provider_revision="fixture-v1",
                    series_ids=("series",),
                    timestamps=(target,),
                    units=("count",),
                    point=((actual + offsets[provider],),),
                    quantiles=None,
                    paths=None,
                    sample_group_id=None,
                    assumptions=("synthetic fixture",),
                )
                forecasts.append(
                    {
                        "dataset": "synthetic",
                        "provider": provider,
                        "split": partition,
                        "origin": origin.isoformat(),
                        "target_times": [target.isoformat()],
                        "series_ids": ["series"],
                        "forecast": forecast.model_dump(mode="json"),
                        "actual": [[actual]],
                        **(
                            {"history": [[actual - 1, actual - 2]]}
                            if provider == "baseline"
                            else {}
                        ),
                    }
                )
    (source_run / "forecasts.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in forecasts)
    )

    result = evaluate_ablation(source_run, manifest, split_file, output)
    table = list(csv.DictReader((output / "ablation.csv").open()))

    assert len(table) == len(providers) + 4
    assert {row["validation_origin_count"] for row in table} == {"4"}
    assert result["validation"]["synthetic"]["origin_count"] == 4
    assert set(
        result["validation"]["synthetic"]["pairwise_diebold_mariano"]["ensemble_mean"]
    ) == set(providers)
    assert result["holdout"] == {
        "status": "reserved_unscored",
        "reserved_origin_rows": 1,
        "forecast_rows": 0,
        "score_rows": 0,
        "residual_rows": 0,
    }
