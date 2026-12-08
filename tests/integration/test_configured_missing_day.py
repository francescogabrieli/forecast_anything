"""A configured forecast completes when a recent day of history is missing."""

import time
from datetime import UTC, datetime, timedelta

from mcp_processes import LocalWorkspace, source_spec

# Inside the seven days the seasonal baseline repeats (2026-10-15 to 2026-10-21).
MISSING_DAY = "2026-10-18"
# Issued before the first forecast day starts, so no target has begun by as_of.
ISSUED = "2026-10-21T12:00:00+00:00"


def _wait_for_job(workspace, job_id):
    job = {}
    for _ in range(300):
        job = workspace.get(f"/v1/jobs/{job_id}")
        if job["state"] in {"completed", "failed"}:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job did not finish: {job}")


def _daily_history_with_gap():
    """Twenty-eight consecutive UTC days ending 2026-10-21; one blank value."""
    start = datetime(2026, 9, 24, tzinfo=UTC)
    rows = ["time,value,published,note"]
    for index in range(28):
        day = (start + timedelta(days=index)).date().isoformat()
        value = "" if day == MISSING_DAY else str(100 + (index % 7) * 10)
        rows.append(f"{day},{value},{day},synthetic")
    return "\n".join(rows) + "\n"


def test_configured_forecast_completes_with_recent_missing_day(tmp_path):
    workspace = LocalWorkspace(tmp_path)
    workspace.history.write_text(_daily_history_with_gap())
    workspace.set_clock(ISSUED)
    with workspace:
        registration = workspace.post("/v1/sources", source_spec(workspace))
        registration_job = _wait_for_job(workspace, registration["job_id"])
        snapshot_id = registration_job["result"]["source_snapshot_ids"][0]
        accepted = workspace.post(
            "/v1/jobs",
            {
                "kind": "configured_run",
                "key": "configured-with-recent-missing-day",
                "source_id": "sales",
                "snapshot_id": snapshot_id,
                "selection": {
                    "provider": "pipeline",
                    "options": {
                        "members": ["seasonal_naive"],
                        "strategy": "mean",
                        "residual_correction": False,
                        "calibration": "none",
                    },
                    "horizon": 7,
                    "baseline_period": 7,
                },
            },
        )
        completed = _wait_for_job(workspace, accepted["job_id"])

        assert completed["state"] == "completed", completed
        run_id = completed["result"]["run_id"]
        run = workspace.get(f"/v1/runs/{run_id}")
        assert run["state"] == "completed"
        baseline = run["results"]["baseline"]
        assert len(baseline["point"][0]) == 7
        assert any(
            text.startswith("seasonal_naive missing_day_fallback")
            for text in baseline["assumptions"]
        ), baseline["assumptions"]
        presentation = workspace.get(f"/v1/runs/{run_id}/presentation")
        assert presentation["baseline_node_id"] == "baseline"
