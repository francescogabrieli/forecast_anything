import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_data import (
    SeriesPanel,
    forecast_jobs,
    outcomes_for,
    request_for,
    validate_selection_origin_minima,
)


def test_jobs_reject_final_and_trim_history_at_last_missing_value():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    timestamps = tuple(start + timedelta(days=index) for index in range(8))
    panel = SeriesPanel(
        "series",
        "count",
        timestamps,
        timestamps,
        (1.0, 2.0, None, 4.0, 5.0, 6.0, 7.0, 8.0),
    )
    specification = {
        "datasets": {
            "tiny": {
                "domain": "synthetic",
                "horizon": 1,
                "period": 1,
                "frequency": "1d",
                "min_history": 2,
                "origin_stride": 1,
            }
        }
    }
    split = {
        "datasets": {
            "tiny": {
                "series": {
                    "series": {
                        "origins": {
                            "exploration": [
                                timestamps[3].isoformat(),
                                timestamps[4].isoformat(),
                            ],
                            "selection": [],
                            "final": [timestamps[5].isoformat()],
                        }
                    }
                }
            }
        }
    }

    jobs = list(forecast_jobs(specification, {"tiny": [panel]}, split, "exploration"))
    job = jobs[0]
    request = request_for(job)
    histories, actual, _ = outcomes_for(job)

    assert len(jobs) == 1
    assert jobs[0].origin == timestamps[4]
    assert [row.event_time for row in request.snapshot.observations] == list(
        timestamps[3:5]
    )
    assert histories == ((4.0, 5.0),)
    assert actual == ((6.0,),)
    with pytest.raises(ValueError, match="exploration or selection only"):
        list(forecast_jobs(specification, {"tiny": [panel]}, split, "final"))


def test_selection_minimum_counts_only_complete_scorable_windows():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    timestamps = tuple(start + timedelta(days=index) for index in range(10))
    panel = SeriesPanel(
        "series",
        "count",
        timestamps,
        timestamps,
        (1.0, 2.0, 3.0, 4.0, 5.0, None, 7.0, 8.0, 9.0, 10.0),
    )
    specification = {
        "datasets": {
            "tiny": {
                "horizon": 1,
                "min_history": 2,
                "min_selection_origins": 3,
            }
        }
    }
    split = {
        "datasets": {
            "tiny": {
                "series": {
                    "series": {
                        "origins": {
                            "selection": [
                                timestamps[2].isoformat(),
                                timestamps[4].isoformat(),
                                timestamps[6].isoformat(),
                                timestamps[7].isoformat(),
                            ]
                        }
                    }
                }
            }
        }
    }

    with pytest.raises(ValueError, match="has 2 scorable origins; requires 3"):
        validate_selection_origin_minima(specification, {"tiny": [panel]}, split)
