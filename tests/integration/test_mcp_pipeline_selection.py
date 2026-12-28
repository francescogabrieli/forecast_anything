"""MCP ForecastSelection routes component choices to the pipeline provider."""

import asyncio

import pytest

pytest.importorskip("mcp", reason="install the optional mcp extra")

from mcp_processes import LocalWorkspace, call, poll_job, source_spec


def test_stdio_configured_forecast_selects_pipeline_provider(tmp_path):
    async def journey(workspace):
        registered = workspace.post("/v1/sources", source_spec(workspace))
        async with workspace.client(source_ids=["sales"]) as client:
            registration = await poll_job(client, registered["job_id"])
            snapshot_id = registration["result"]["source_snapshot_ids"][0]
            accepted = await call(
                client,
                "submit_configured_forecast",
                key="pipeline-through-mcp",
                source_id="sales",
                snapshot_id=snapshot_id,
                selection={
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
            )
            completed = await poll_job(client, accepted["job_id"])
            run = await call(client, "get_run", run_id=completed["result"]["run_id"])

        assert run["state"] == "completed"
        assert run["actual_provider"]["model"] == "pipeline"

    with LocalWorkspace(tmp_path) as workspace:
        asyncio.run(asyncio.wait_for(journey(workspace), timeout=240))
