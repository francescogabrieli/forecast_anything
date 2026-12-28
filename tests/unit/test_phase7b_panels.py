import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytest.importorskip("resource", reason="the benchmark runners need Unix")

from benchmarks.phase1b_data import SeriesPanel
from benchmarks.phase7b_origins import PRIMARY_DATASETS, enumerate_origins
from benchmarks.phase7b_panels import CHECKPOINT, _read_checkpoint
from benchmarks.phase7b_store import TimestralPanelStore
from forecast_anything.uncertainty.history_panels import PANEL_CAP

DAY = timedelta(days=1)
START = datetime(2020, 1, 1, tzinfo=UTC)


def _record(origin, actual_offset, *, horizon=3, series=("s",), available_shift=0):
    """A synthetic checkpoint record for one origin; targets available `available_shift` days late."""
    median = [[float(10 + actual_offset + k) for k in range(horizon)] for _ in series]
    actual = [[float(12 + actual_offset + k) for k in range(horizon)] for _ in series]
    targets = [(origin + DAY * (k + 1)).isoformat() for k in range(horizon)]
    last_target = origin + DAY * horizon + DAY * available_shift
    return {
        "key": f"wikipedia|{origin.isoformat()}|{'|'.join(series)}",
        "dataset": "wikipedia",
        "domain": "web_traffic",
        "origin": origin.isoformat(),
        "series_ids": list(series),
        "targets": targets,
        "selection_end": (START + DAY * 10000).isoformat(),
        "median": median,
        "point": median,
        "actual": actual,
        "target_available": [last_target.isoformat() for _ in series],
        "latency_ms": 1.0,
    }


def _write_checkpoint(directory, records, identity=None):
    identity = identity or {"schema": "test", "calls": len(records)}
    lines = [json.dumps({"type": "header", "identity": identity}, sort_keys=True)]
    lines += [json.dumps(record, sort_keys=True) for record in records]
    (directory / CHECKPOINT).write_text("\n".join(lines) + "\n")


def test_a_panel_with_a_target_matured_after_the_evaluated_origin_is_not_eligible(
    tmp_path,
):
    cutoff = START + DAY * 20
    early = _record(START + DAY * 5, 0.0)
    late = _record(
        START + DAY * 18, 0.0, available_shift=4
    )  # targets mature after the cutoff
    _write_checkpoint(tmp_path, [early, late])

    panels, origins, eligible = TimestralPanelStore(tmp_path).panels(
        "wikipedia", ("s",), 3, cutoff
    )

    assert eligible == 1
    assert origins == [START + DAY * 5]
    assert panels.shape == (1, 3)


def test_the_most_recent_cap_panels_are_kept_and_the_cap_is_declared():
    records = [
        _record(START + DAY * index, float(index)) for index in range(PANEL_CAP + 40)
    ]
    with tempfile.TemporaryDirectory() as temp:
        _write_checkpoint(Path(temp), records)
        panels, origins, eligible = TimestralPanelStore(Path(temp)).panels(
            "wikipedia", ("s",), 3, START + DAY * (PANEL_CAP + 60)
        )
    assert eligible == PANEL_CAP + 40
    assert panels.shape[0] == PANEL_CAP
    assert origins[-1] == START + DAY * (PANEL_CAP + 39)


def test_changing_actuals_after_the_evaluated_origin_changes_neither_panels_nor_trajectories(
    tmp_path,
):
    cutoff = START + DAY * 20
    base = [_record(START + DAY * index, float(index)) for index in range(5, 15)]
    shifted = [json.loads(json.dumps(record)) for record in base]
    for record in shifted:
        # Alter only values whose targets are after the evaluated origin.
        if datetime.fromisoformat(record["origin"]) + DAY * 3 > cutoff:
            record["actual"] = [
                [value + 1000.0 for value in row] for row in record["actual"]
            ]
    first_dir, second_dir = tmp_path / "a", tmp_path / "b"
    first_dir.mkdir()
    second_dir.mkdir()
    _write_checkpoint(first_dir, base)
    _write_checkpoint(second_dir, shifted)

    first = TimestralPanelStore(first_dir).panels("wikipedia", ("s",), 3, cutoff)
    second = TimestralPanelStore(second_dir).panels("wikipedia", ("s",), 3, cutoff)

    assert first[2] == second[2]
    assert np.array_equal(first[0], second[0])


def test_origins_never_have_targets_past_the_selection_end():
    horizon = 3
    count = 60
    series_values = [float(index % 7) for index in range(count)]
    timestamps = tuple(START + DAY * index for index in range(count))
    panel = SeriesPanel(
        series_id="s",
        unit="views",
        timestamps=timestamps,
        available_at=timestamps,
        values=tuple(series_values),
    )
    datasets = {name: [] for name in PRIMARY_DATASETS}
    datasets["wikipedia"] = [panel]
    specification = {
        "datasets": {
            name: {
                "domain": "web_traffic",
                "horizon": horizon,
                "min_history": 5,
                "selection_stride": 2,
                "period": 7,
                "frequency": "1d",
                "unit": "views",
            }
            for name in PRIMARY_DATASETS
        }
    }
    selection_end = START + DAY * 40
    split = {
        "datasets": {
            "wikipedia": {
                "series": {
                    "s": {"boundaries": {"selection_end": selection_end.isoformat()}}
                }
            }
        }
    }

    calls = enumerate_origins(specification, datasets, split)

    assert calls, "some historical origins must exist"
    for call in calls:
        assert call.job.targets[-1] <= selection_end
        assert call.origin >= timestamps[4]  # first origin has min_history observations
    assert all(call.job.partition == "historical" for call in calls)


def test_resume_reads_completed_records_once_and_refuses_another_identity(tmp_path):
    identity = {"schema": "test", "calls": 2}
    records = [_record(START + DAY * index, 0.0) for index in range(2)]
    _write_checkpoint(tmp_path, records, identity)
    path = tmp_path / CHECKPOINT

    done = _read_checkpoint(path, identity)
    assert set(done) == {record["key"] for record in records}
    assert _read_checkpoint(path, identity) == done

    with pytest.raises(ValueError, match="refusing to resume"):
        _read_checkpoint(path, {"schema": "test", "calls": 3})


def test_a_duplicated_call_is_an_error_not_a_silent_double_count(tmp_path):
    identity = {"schema": "test"}
    record = _record(START, 0.0)
    _write_checkpoint(tmp_path, [record, record], identity)
    with pytest.raises(ValueError, match="duplicated"):
        _read_checkpoint(tmp_path / CHECKPOINT, identity)


def test_a_partial_trailing_line_is_truncated_before_resuming(tmp_path):
    identity = {"schema": "test"}
    _write_checkpoint(tmp_path, [_record(START, 0.0)], identity)
    path = tmp_path / CHECKPOINT
    with path.open("a") as stream:
        stream.write('{"key": "incomplete')
    done = _read_checkpoint(path, identity)
    assert len(done) == 1
    assert path.read_text().endswith("\n")
