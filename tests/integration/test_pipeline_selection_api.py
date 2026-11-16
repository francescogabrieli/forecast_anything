"""The HTTP configured-run API accepts a pipeline ForecastSelection."""

import time

from mcp_processes import LocalWorkspace, source_spec


def _wait_for_job(workspace, job_id):
    for _ in range(100):
        job = workspace.get(f"/v1/jobs/{job_id}")
        if job["state"] in {"completed", "failed"}:
            return job
        time.sleep(0.05)
    raise AssertionError("configured pipeline job did not finish")


def test_http_configured_run_selects_pipeline_provider(tmp_path):
    with LocalWorkspace(tmp_path) as workspace:
        registration = workspace.post("/v1/sources", source_spec(workspace))
        registration_job = _wait_for_job(workspace, registration["job_id"])
        snapshot_id = registration_job["result"]["source_snapshot_ids"][0]
        accepted = workspace.post(
            "/v1/jobs",
            {
                "kind": "configured_run",
                "key": "pipeline-through-api",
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
                    "horizon": 1,
                    "baseline_period": 1,
                },
            },
        )
        completed = _wait_for_job(workspace, accepted["job_id"])

        assert completed["state"] == "completed", completed
        run_id = completed["result"]["run_id"]
        run = workspace.get(f"/v1/runs/{run_id}")
        assert run["state"] == "completed"
        assert run["actual_provider"]["model"] == "pipeline"
