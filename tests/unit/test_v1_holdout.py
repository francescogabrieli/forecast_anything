"""The V1 holdout runner's guards, criterion and report, on synthetic data only."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytest.importorskip("resource", reason="the benchmark runners need Unix")

from benchmarks import v1_holdout
from benchmarks.phase1b_data import SeriesPanel, forecast_jobs
from benchmarks.phase1b_pipeline import _metric_rows
from benchmarks.v1_holdout_report import PRIMARY, evaluate, render_markdown

ORIGIN = datetime(2026, 1, 1, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


def test_recorded_protocol_hash_matches_the_tracked_protocol():
    assert v1_holdout.protocol_sha256() == v1_holdout.PROTOCOL_SHA256


def _approved(monkeypatch):
    monkeypatch.setenv(v1_holdout.APPROVAL, "1")


def test_refuses_without_the_flag_or_the_approval(tmp_path, monkeypatch):
    with pytest.raises(v1_holdout.HoldoutRefused, match="consume-final-holdout"):
        v1_holdout.check_preconditions(tmp_path, consume=False)
    monkeypatch.delenv(v1_holdout.APPROVAL, raising=False)
    with pytest.raises(v1_holdout.HoldoutRefused, match=v1_holdout.APPROVAL):
        v1_holdout.check_preconditions(tmp_path, consume=True)


def test_refuses_a_changed_protocol(tmp_path, monkeypatch):
    _approved(monkeypatch)
    changed = tmp_path / "protocol.md"
    changed.write_text(v1_holdout.PROTOCOL.read_text() + "\nedited\n")
    with pytest.raises(v1_holdout.HoldoutRefused, match="protocol hash"):
        v1_holdout.check_preconditions(tmp_path, consume=True, protocol=changed)


def test_refuses_a_second_evaluation(tmp_path, monkeypatch):
    _approved(monkeypatch)
    assert v1_holdout.check_preconditions(tmp_path, consume=True)
    (tmp_path / v1_holdout.REPORT).write_text("{}")
    with pytest.raises(v1_holdout.HoldoutRefused, match="already been evaluated"):
        v1_holdout.check_preconditions(tmp_path, consume=True)


def test_development_paths_still_refuse_final():
    with pytest.raises(ValueError, match="exploration or selection only"):
        list(forecast_jobs({"datasets": {}}, {}, {"datasets": {}}, "final"))
    with pytest.raises(ValueError, match="forbidden"):
        _metric_rows([_artifact("m4_daily", "macro", {"ets": 1.0}, offset=0)])


def test_final_jobs_cover_only_the_primary_datasets():
    timestamps = tuple(ORIGIN + timedelta(days=index) for index in range(10))
    panel = SeriesPanel("s", "count", timestamps, timestamps, tuple(range(10)))
    config = {
        "domain": "macro",
        "horizon": 2,
        "period": 1,
        "frequency": "1d",
        "min_history": 2,
        "origin_stride": 1,
    }
    split = {
        "datasets": {
            name: {"series": {"s": {"origins": {"final": [timestamps[5].isoformat()]}}}}
            for name in ("m4_daily", "gift_solar")
        }
    }
    specification = {"datasets": {"m4_daily": config, "gift_solar": config}}
    jobs, keys = v1_holdout.final_jobs(
        specification, {"m4_daily": [panel], "gift_solar": [panel]}, split
    )
    assert [job.dataset for job in jobs] == ["m4_daily"]
    assert len(keys) == 1


def _forecast(name, points, spread):
    targets = tuple(ORIGIN + timedelta(days=1 + index) for index in range(2))
    return {
        "provider_id": name,
        "provider_revision": "fixture",
        "series_ids": ["s"],
        "timestamps": [value.isoformat() for value in targets],
        "units": ["count"],
        "point": [points],
        "quantiles": {
            "0.1": [[value - spread for value in points]],
            "0.5": [points],
            "0.9": [[value + spread for value in points]],
        },
        "paths": None,
        "sample_group_id": None,
        "assumptions": [],
    }


def _artifact(dataset, domain, errors, *, offset):
    actual = [10.0, 12.0]
    forecasts = {
        name: _forecast(name, [a + error for a in actual], 1.0)
        for name, error in errors.items()
    }
    return {
        "dataset": dataset,
        "domain": domain,
        "split": "final",
        "origin": (ORIGIN + timedelta(days=offset)).isoformat(),
        "horizon": 2,
        "period": 1,
        "stride": 1,
        "actual": [actual],
        "series_context": {
            "s": {
                "history_scale": 2.0,
                "recent_history": [{"value": 9.0}, {"value": 11.0}],
            }
        },
        "forecasts": forecasts,
    }


def _artifacts(macro_123m_error):
    rows = []
    for dataset, domain in PRIMARY.items():
        for offset in range(6):
            errors = {
                "seasonal_naive": 4.0,
                "ets": 3.0,
                "theta": 3.0,
                "autoarima": 3.0,
                "timestral_28m": 1.0,
                "timestral_123m": 1.0,
            }
            if domain == "macro":
                errors["timestral_123m"] = macro_123m_error
            rows.append(_artifact(dataset, domain, errors, offset=offset))
    return rows


def test_criterion_passes_when_the_choice_matches_the_best_single():
    report = evaluate(_artifacts(1.0))
    assert report["passed"] is True
    assert {item["domain"] for item in report["primary"]} == set(PRIMARY.values())
    assert all(item["mase_ratio"] == pytest.approx(1.0) for item in report["primary"])
    # A tie goes to the simpler 28M reference.
    assert {item["reference"] for item in report["primary"]} == {"timestral_28m"}
    comparators = {item["comparator"] for item in report["secondary"]}
    assert comparators == {"seasonal_naive", "ets", "theta", "autoarima"}


def test_criterion_fails_when_the_choice_loses_on_the_holdout():
    report = evaluate(_artifacts(1.5))
    macro = next(item for item in report["primary"] if item["domain"] == "macro")
    assert macro["reference"] == "timestral_28m"
    assert macro["mase_ratio"] == pytest.approx(1.5)
    assert macro["passed"] is False
    assert report["passed"] is False
    text = render_markdown(report, {"protocol_sha256": "abc", "git_head": "def"})
    assert "**not passed**" in text and "| macro |" in text


def test_evaluation_rejects_development_or_exploratory_rows():
    rows = _artifacts(1.0)
    rows[0] = {**rows[0], "split": "selection"}
    with pytest.raises(ValueError, match="final-partition"):
        evaluate(rows)
    rows = _artifacts(1.0)
    rows[0] = {**rows[0], "dataset": "gift_solar"}
    with pytest.raises(ValueError, match="primary datasets"):
        evaluate(rows)
