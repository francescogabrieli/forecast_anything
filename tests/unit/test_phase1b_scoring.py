import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from forecast_anything.contracts import ForecastResult

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_scoring import panel_bootstrap, score_window, summarize


def _forecast():
    origin = datetime(2020, 1, 1, tzinfo=UTC)
    return ForecastResult(
        provider_id="fixture",
        provider_revision="v1",
        series_ids=("one", "two"),
        timestamps=(origin + timedelta(days=1), origin + timedelta(days=2)),
        units=("count", "count"),
        point=((2.0, 3.0), (4.0, 5.0)),
        quantiles={
            "0.05": ((0.0, 1.0), (2.0, 3.0)),
            "0.1": ((0.5, 1.5), (2.5, 3.5)),
            "0.25": ((1.0, 2.0), (3.0, 4.0)),
            "0.5": ((2.0, 3.0), (4.0, 5.0)),
            "0.75": ((3.0, 4.0), (5.0, 6.0)),
            "0.9": ((3.5, 4.5), (5.5, 6.5)),
            "0.95": ((4.0, 5.0), (6.0, 7.0)),
        },
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )


def test_window_scores_quantile_metrics_and_coverage_levels():
    result = score_window(
        _forecast(),
        ((2.0, 3.0), (4.0, 6.0)),
        ((0.0, 1.0, 2.0, 3.0), (2.0, 3.0, 4.0, 5.0)),
        1,
        (1.0, 1.0),
    )

    assert result["mase"] == pytest.approx(0.25)
    assert result["wql"] is not None
    assert result["crps"] is not None
    assert result["coverage"] == {"0.5": 1.0, "0.8": 1.0, "0.9": 1.0}


def test_panel_bootstrap_resamples_series_and_is_reproducible():
    rows = []
    for series in ("a", "b"):
        for index in range(5):
            origin = (
                datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index * 7)
            ).isoformat()
            rows.extend(
                (
                    {
                        "series_id": series,
                        "origin": origin,
                        "split": "selection",
                        "provider": "model",
                        "scores": {"mase": 1.0 + index / 10},
                    },
                    {
                        "series_id": series,
                        "origin": origin,
                        "split": "selection",
                        "provider": "baseline",
                        "scores": {"mase": 2.0 + index / 10},
                    },
                )
            )

    first = panel_bootstrap(
        rows,
        "model",
        "baseline",
        "mase",
        horizon=14,
        stride=7,
        seed=19,
        samples=300,
    )
    second = panel_bootstrap(
        rows,
        "model",
        "baseline",
        "mase",
        horizon=14,
        stride=7,
        seed=19,
        samples=300,
    )

    assert first == second
    assert first["series_count"] == 2
    assert first["block_size"] == 2
    assert first["lower"] > 0
    assert first["relative_skill_lower"] > 0
    model_mean = sum(1.0 + index / 10 for index in range(5)) / 5
    baseline_mean = sum(2.0 + index / 10 for index in range(5)) / 5
    assert first["relative_skill"] == pytest.approx(1 - model_mean / baseline_mean)


def test_domain_summary_averages_each_series_before_domain():
    rows = [
        {
            "domain": "macro",
            "horizon": 14,
            "provider": "model",
            "split": "selection",
            "series_id": "one",
            "scores": {"mase": 1.0},
        },
        *[
            {
                "domain": "macro",
                "horizon": 14,
                "provider": "model",
                "split": "selection",
                "series_id": "two",
                "scores": {"mase": 3.0},
            }
            for _ in range(3)
        ],
    ]

    summary = summarize(rows)

    assert summary[("macro", 14, "model")]["mase"] == 2.0
    assert summary[("macro", 14, "model")]["series_count"] == 2
