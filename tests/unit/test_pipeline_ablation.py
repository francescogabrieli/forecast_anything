import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytest.importorskip("resource", reason="the benchmark runners need Unix")

from benchmarks import pipeline_ablation
from benchmarks.prepare import digest


def _reusable_run(tmp_path: Path, split: str):
    output = tmp_path / "run-01"
    output.mkdir()
    artifact = output / "forecast_artifacts.jsonl"
    artifact.write_text(json.dumps({"split": split}) + "\n")
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text("manifest: frozen\n")
    metadata = {
        "replicate": 1,
        "manifest_sha256": digest(manifest),
        "split_sha256": "frozen-split",
        "artifact_sha256": digest(artifact),
        "artifact_rows": 1,
        "partitions_scored": ["exploration", "selection"],
        "holdout_forecasts": 0,
    }
    (output / "run.json").write_text(json.dumps(metadata))
    args = SimpleNamespace(
        reuse_artifacts=artifact,
        split_file=tmp_path / "split.json",
        manifest=manifest,
        prepared=tmp_path / "prepared",
        replicate=1,
    )
    return args


def test_reusable_artifacts_accept_only_frozen_development_partitions(
    tmp_path, monkeypatch
):
    args = _reusable_run(tmp_path, "exploration")
    monkeypatch.setattr(
        pipeline_ablation,
        "validate_frozen_phase1b",
        lambda *_args: {"split_sha256": "frozen-split"},
    )

    metadata, artifacts = pipeline_ablation._load_reusable_artifacts(args)

    assert metadata["holdout_forecasts"] == 0
    assert artifacts == [{"split": "exploration"}]


def test_reusable_artifacts_reject_reserved_holdout_rows(tmp_path, monkeypatch):
    args = _reusable_run(tmp_path, "final")
    monkeypatch.setattr(
        pipeline_ablation,
        "validate_frozen_phase1b",
        lambda *_args: {"split_sha256": "frozen-split"},
    )

    with pytest.raises(ValueError, match="reserved rows"):
        pipeline_ablation._load_reusable_artifacts(args)


def test_m5_report_contains_per_series_pre_post_mae_ratios():
    scores = [
        {
            "dataset": "m5_hierarchy",
            "split": "selection",
            "series_id": "m5:total",
            "provider": "ensemble_timestral_28m",
            "scores": {"mae": 10.0},
        },
        {
            "dataset": "m5_hierarchy",
            "split": "selection",
            "series_id": "m5:total",
            "provider": "ensemble_timestral_28m",
            "scores": {"mae": 8.0},
        },
        {
            "dataset": "m5_hierarchy",
            "split": "selection",
            "series_id": "m5:total",
            "provider": "pipeline_timestral_28m_residual",
            "scores": {"mae": 6.0},
        },
        {
            "dataset": "m5_hierarchy",
            "split": "selection",
            "series_id": "m5:total",
            "provider": "pipeline_timestral_28m_residual",
            "scores": {"mae": 4.0},
        },
    ]

    result = pipeline_ablation._m5_residual_series_mae(scores)

    assert result[0]["series_id"] == "m5:total"
    assert result[0]["timestral_28m_ensemble_mae"] == 9.0
    assert result[0]["timestral_28m_corrected_mae"] == 5.0
    assert result[0]["timestral_28m_mae_ratio"] == pytest.approx(5 / 9)
