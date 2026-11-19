import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_splits import _targets, freeze_phase1b
from benchmarks.prepare import digest


def _inputs(tmp_path, *, historical=()):
    benchmark_dir = tmp_path / "benchmarks"
    split_dir = benchmark_dir / "splits"
    split_dir.mkdir(parents=True)
    history = {
        "schema_version": 1,
        "series": {
            "sales": {
                "target_timestamps": list(historical),
            }
        },
    }
    (split_dir / "historical_targets.json").write_text(json.dumps(history))
    manifest = benchmark_dir / "phase1b-manifest.yaml"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "historical_targets_file": "splits/historical_targets.json",
                "datasets": {
                    "sales": {
                        "domain": "retail",
                        "horizon": 2,
                        "period": 1,
                        "origin_stride": 1,
                        "min_history": 2,
                        "split_bounds": {
                            "exploration_start": "2026-01-01T00:00:00Z",
                            "exploration_end": "2026-01-02T00:00:00Z",
                            "selection_start": "2026-01-03T00:00:00Z",
                            "selection_end": "2026-01-04T00:00:00Z",
                            "final_start": "2026-01-07T00:00:00Z",
                            "final_end": "2026-01-08T00:00:00Z",
                        },
                    }
                },
            }
        )
    )
    prepared = tmp_path / "prepared"
    prepared.mkdir()
    data_path = prepared / "sales.csv"
    data_path.write_text(
        "series_id,event_time,available_at,value,unit\n"
        + "".join(
            f"sales,2026-01-{day:02}T00:00:00Z,2026-01-{day:02}T00:00:00Z,"
            f"{('HOLDOUT_SENTINEL' if day >= 5 else day)},count\n"
            for day in range(1, 11)
        )
    )
    (prepared / "preparation.json").write_text(
        json.dumps(
            {
                "manifest_sha256": digest(manifest),
                "datasets": {"sales": {"prepared_sha256": digest(data_path)}},
            }
        )
    )
    return manifest, prepared


def test_freeze_hashes_each_calendar_and_partition_without_reading_target_values(
    tmp_path,
):
    manifest, prepared = _inputs(tmp_path)

    frozen = freeze_phase1b(manifest, prepared)

    series = frozen["datasets"]["sales"]["series"]["sales"]
    assert series["calendar_count"] == 10
    assert series["origin_count"]["exploration"] > 0
    assert series["origin_count"]["selection"] > 0
    assert series["origin_count"]["final"] > 0
    assert "HOLDOUT_SENTINEL" not in json.dumps(frozen)
    assert series["calendar_sha256"]
    assert series["origin_sha256"]["final"]


def test_selection_target_labels_do_not_overlap_reserved_final_targets(tmp_path):
    manifest, prepared = _inputs(tmp_path)
    series = freeze_phase1b(manifest, prepared)["datasets"]["sales"]["series"]["sales"]
    calendar = tuple(datetime(2026, 1, day, tzinfo=UTC) for day in range(1, 11))
    selection = tuple(
        datetime.fromisoformat(value) for value in series["origins"]["selection"]
    )
    final = tuple(datetime.fromisoformat(value) for value in series["origins"]["final"])

    assert not set(_targets(calendar, selection, 2)).intersection(
        _targets(calendar, final, 2)
    )


def test_freeze_rejects_final_targets_that_reuse_historical_target_timestamps(tmp_path):
    manifest, prepared = _inputs(tmp_path, historical=("2026-01-08T00:00:00+00:00",))

    with pytest.raises(ValueError, match="historical target"):
        freeze_phase1b(manifest, prepared)


def test_calendar_change_changes_split_hash(tmp_path):
    manifest, prepared = _inputs(tmp_path)
    first = freeze_phase1b(manifest, prepared)
    path = prepared / "sales.csv"
    path.write_text(
        path.read_text().replace("2026-01-10T00:00:00Z", "2026-01-11T00:00:00Z")
    )
    preparation_path = prepared / "preparation.json"
    preparation = json.loads(preparation_path.read_text())
    preparation["datasets"]["sales"]["prepared_sha256"] = digest(path)
    preparation_path.write_text(json.dumps(preparation))
    second = freeze_phase1b(manifest, prepared)

    assert first["split_sha256"] != second["split_sha256"]


def test_partition_specific_stride_is_frozen_and_applied(tmp_path):
    manifest, prepared = _inputs(tmp_path)
    payload = json.loads(manifest.read_text())
    payload["datasets"]["sales"]["selection_stride"] = 2
    manifest.write_text(json.dumps(payload))
    preparation_path = prepared / "preparation.json"
    preparation = json.loads(preparation_path.read_text())
    preparation["manifest_sha256"] = digest(manifest)
    preparation_path.write_text(json.dumps(preparation))

    frozen = freeze_phase1b(manifest, prepared)
    series = frozen["datasets"]["sales"]["series"]["sales"]

    assert series["strides"]["selection"] == 2
    assert series["origins"]["selection"] == ["2026-01-04T00:00:00+00:00"]


def test_freeze_enforces_minimum_validation_origin_count(tmp_path):
    manifest, prepared = _inputs(tmp_path)
    payload = json.loads(manifest.read_text())
    payload["datasets"]["sales"]["min_selection_origins"] = 3
    manifest.write_text(json.dumps(payload))
    preparation_path = prepared / "preparation.json"
    preparation = json.loads(preparation_path.read_text())
    preparation["manifest_sha256"] = digest(manifest)
    preparation_path.write_text(json.dumps(preparation))

    with pytest.raises(ValueError, match="requires 3"):
        freeze_phase1b(manifest, prepared)
