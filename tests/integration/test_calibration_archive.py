import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.calibration_source import _window

ORIGIN = datetime(2022, 12, 31, tzinfo=UTC)
DAY = timedelta(days=1)


def test_archived_feedback_retains_each_targets_actual_availability():
    dates = (ORIGIN + DAY, ORIGIN + 2 * DAY)
    later = ORIGIN + 3 * DAY
    run = {
        "state": "completed",
        "as_of": ORIGIN.isoformat(),
        "results": {
            "baseline": {
                "series_ids": ["sales"],
                "units": ["items"],
                "provider_id": "timestral",
                "provider_revision": "pinned",
                "timestamps": [date.isoformat() for date in dates],
                "point": [[0.0, 0.0]],
                "quantiles": {
                    str(level): [[level, level]]
                    for level in (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)
                },
                "paths": None,
                "sample_group_id": None,
                "assumptions": [],
            },
        },
    }
    snapshot = {
        "observations": [
            {
                "series_id": "sales",
                "unit": "items",
                "event_time": date.isoformat(),
                "available_at": available.isoformat(),
                "value": float(index + 1),
            }
            for index, (date, available) in enumerate(
                zip(dates, (dates[0], later), strict=True)
            )
        ]
    }
    panel = {
        "origin": ORIGIN.isoformat(),
        "split": "selection",
        "run_id": "r",
        "provider": "timestral",
        "provider_revision": "pinned",
        "manifest_sha256": "hash",
        "series_ids": ["sales"],
        "target_timestamps": [date.isoformat() for date in dates],
        "evaluation_id": "e",
        "actuals_snapshot_id": "s",
        "available_at": later.isoformat(),
        "errors": [[1.0, 2.0]],
    }
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(
            """
            CREATE TABLE runs (run_id, idempotency_key, content);
            CREATE TABLE snapshots (snapshot_id, content);
            CREATE TABLE evaluations (evaluation_id, run_id, actuals_snapshot_id);
            INSERT INTO evaluations VALUES ('e', 'r', 's');
            """
        )
        db.execute(
            "INSERT INTO runs VALUES (?, ?, ?)",
            (
                "r",
                f"benchmark:hash:retail:{ORIGIN.isoformat()}:timestral",
                json.dumps(run),
            ),
        )
        db.execute("INSERT INTO snapshots VALUES (?, ?)", ("s", json.dumps(snapshot)))
        config = {"series_id": "sales", "unit": "items"}
        _, cells = _window(db, panel, "retail", dates, "hash", config, "pinned")
        assert [cell.available_at for cell in cells] == [dates[0], later]

        panel["available_at"] = dates[0].isoformat()
        with pytest.raises(ValueError, match="snapshot availability"):
            _window(db, panel, "retail", dates, "hash", config, "pinned")
