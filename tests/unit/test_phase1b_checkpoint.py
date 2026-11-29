import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_checkpoint import ForecastCheckpoint, forecast_job_key


def _record(key, split="selection"):
    return {
        "job_key": key,
        "artifact": {"dataset": "tiny", "split": split, "forecasts": {}},
        "latency_seconds": {"seasonal_naive": 0.01},
    }


def test_checkpoint_resumes_completed_jobs_and_discards_truncated_tail(tmp_path):
    identity = {"manifest_sha256": "manifest", "split_sha256": "split"}
    key = forecast_job_key("tiny", "selection", "2026-01-01T00:00:00+00:00", ("a",))
    first = ForecastCheckpoint(tmp_path, identity, {key})
    first.append(_record(key))
    with (tmp_path / "forecast_checkpoint.jsonl").open("ab") as stream:
        stream.write(b'{"partial":')

    resumed = ForecastCheckpoint(tmp_path, identity, {key})

    assert resumed.records == {key: _record(key)}
    assert (tmp_path / "forecast_checkpoint.jsonl").read_bytes().endswith(b"\n")


def test_checkpoint_rejects_different_frozen_identity_and_holdout_rows(tmp_path):
    key = forecast_job_key("tiny", "exploration", "origin", ("a",))
    checkpoint = ForecastCheckpoint(tmp_path, {"split_sha256": "first"}, {key})
    with pytest.raises(ValueError, match="does not match"):
        ForecastCheckpoint(tmp_path, {"split_sha256": "second"}, {key})

    with pytest.raises(ValueError, match="reserved holdout"):
        checkpoint.append(_record(key, split="final"))


def test_only_the_v1_holdout_checkpoint_stores_and_resumes_final_rows(tmp_path):
    key = forecast_job_key("tiny", "final", "origin", ("a",))
    checkpoint = ForecastCheckpoint(tmp_path, {"v": 1}, {key}, splits=("final",))
    checkpoint.append(_record(key, split="final"))
    resumed = ForecastCheckpoint(tmp_path, {"v": 1}, {key}, splits=("final",))
    assert key in resumed.records
    with pytest.raises(ValueError, match="reserved holdout"):
        ForecastCheckpoint(tmp_path, {"v": 1}, {key})
