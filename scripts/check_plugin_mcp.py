"""Forecast a CSV through the plugin's own MCP command, as an assistant would.

Run it with the Python of the installed tool, after ``setup`` or with ``up``
running on the default workspace. It uses the real launcher from the plugin's
.mcp.json, the installed program and the local model.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from forecast_anything.workspace_paths import default_workspace

PLUGIN = (
    Path(__file__).resolve().parents[1]
    / "packaging"
    / "claude-code-plugin"
    / "forecast-anything"
)


def plugin_command() -> tuple[str, list[str]]:
    servers = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))
    server = servers["mcpServers"]["forecast-anything"]
    args = [a.replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)) for a in server["args"]]
    return server["command"], args


def write_sales(path: Path, today: datetime) -> None:
    rows = ["time,value,published"]
    for age in range(90, 0, -1):
        day = today - timedelta(days=age)
        rows.append(
            f"{day:%Y-%m-%d},{100 + day.weekday() * 5 + age % 3},{day:%Y-%m-%d}"
        )
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


async def call(client, name: str, **arguments):
    result = await client.call_tool(name, arguments)
    envelope = result.structured_content
    if result.is_error or not envelope or not envelope.get("ok"):
        raise SystemExit(f"{name} failed: {envelope}")
    print(f"{name}: ok", flush=True)
    return envelope["data"]


async def completed(client, job_id: str) -> dict:
    for _ in range(600):
        job = await call(client, "get_job", job_id=job_id)
        if job["state"] == "completed":
            return job
        if job["state"] in {"failed", "cancelled"}:
            raise SystemExit(f"job {job_id}: {job}")
        await asyncio.sleep(1)
    raise SystemExit(f"job {job_id} did not finish")


async def journey() -> None:
    today = datetime.now(UTC)
    csv = default_workspace() / "sources" / "sales.csv"
    write_sales(csv, today)
    constants = {
        "revision": "1",
        "series_id": "sales",
        "unit": "count",
        "frequency": "1d",
        "timezone": "UTC",
        "calendar": "gregorian",
        "missing_values": [""],
    }
    spec = {
        "source_id": "sales",
        "kind": "csv",
        "location": str(csv),
        "refresh_seconds": 86400,
        "mapping": {
            "event_time": "time",
            "value": "value",
            "available_at": "published",
            **{name: {"constant": value} for name, value in constants.items()},
        },
    }
    command, args = plugin_command()
    server = StdioServerParameters(command=command, args=args, env=dict(os.environ))
    async with Client(stdio_client(server), read_timeout_seconds=300) as client:
        diagnostics = await call(client, "get_diagnostics")
        if not diagnostics["ready"]:
            raise SystemExit(f"service is not ready: {diagnostics}")
        as_of = today.isoformat()
        preview = await call(client, "preview_csv_source", spec=spec, as_of=as_of)
        accepted = await call(
            client,
            "confirm_csv_source",
            spec=spec,
            key="acceptance-capture",
            proposal_version=preview["proposal_version"],
            as_of=as_of,
        )
        capture = await completed(client, accepted["job_id"])
        forecast = await call(
            client,
            "submit_configured_forecast",
            key="acceptance-forecast",
            source_id="sales",
            snapshot_id=capture["result"]["source_snapshot_ids"][0],
            selection={"provider": "chronos_3_small", "horizon": 7},
        )
        run = await completed(client, forecast["job_id"])
        await call(client, "get_forecast_presentation", run_id=run["result"]["run_id"])
    print("The installed program forecast a CSV file through the plugin command.")


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(journey())
