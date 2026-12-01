"""A live forecast of a public series flags started periods and is scored later."""

from datetime import timedelta

from api_fixtures import T, setup

from forecast_anything.connectors import public
from forecast_anything.jobs import JobQueue
from forecast_anything.worker import Worker


def fake_npm(url):
    start, end = url.split("/range/")[1].split("/")[0].split(":")
    first = T.date().fromisoformat(start)
    count = (T.date().fromisoformat(end) - first).days + 1
    return {
        "downloads": [
            {"day": f"{first + timedelta(days=n)}", "downloads": 100 + (n % 7) * 10}
            for n in range(count)
        ]
    }


def run_jobs(ledger, runtime, now):
    runtime.clock = ledger.clock = lambda: now
    Worker(runtime, JobQueue(ledger)).run_due(now)


def test_live_public_forecast_scores_only_periods_not_started(tmp_path, monkeypatch):
    monkeypatch.setattr(public, "fetch_json", fake_npm)
    monkeypatch.setattr(public, "_today", lambda: T.date())
    ledger, runtime, client = setup(tmp_path)
    registration = client.post(
        "/v1/sources/public",
        json={
            "source_id": "react",
            "provider": "npm_downloads",
            "target": "react",
            "start": f"{T.date() - timedelta(days=60)}",
        },
    ).json()
    run_jobs(ledger, runtime, T)
    captured = client.get(f"/v1/jobs/{registration['job_id']}").json()["result"]
    issued = client.post(
        "/v1/jobs",
        json={
            "kind": "configured_run",
            "key": "live",
            "source_id": "react",
            "snapshot_id": captured["source_snapshot_ids"][0],
            "selection": {
                "provider": "seasonal_naive",
                "horizon": 4,
                "options": {"period": 7},
            },
        },
    )
    assert issued.status_code == 202, issued.text
    run_jobs(ledger, runtime, T)
    run_job = client.get(f"/v1/jobs/{issued.json()['job_id']}").json()
    assert run_job["state"] == "completed", run_job
    run_id = run_job["result"]["run_id"]

    # The last published day is T-2, so the forecast starts at T-1: T-1 and T
    # had already started at issuance (as_of T) and are flagged, not dropped.
    presentation = client.get(f"/v1/runs/{run_id}/presentation").json()
    model = [p for p in presentation["points"] if p["node_id"] == "model"]
    assert [p["timestamp"][:10] for p in model] == [
        f"{T.date() + timedelta(days=n)}" for n in (-1, 0, 1, 2)
    ]
    assert [p.get("started_before_issue", False) for p in model] == [
        True,
        True,
        False,
        False,
    ]

    later = T + timedelta(days=6)
    monkeypatch.setattr(public, "_today", lambda: later.date())
    refreshed = client.post("/v1/sources/react/refresh", json={"key": "actuals"})
    assert refreshed.status_code == 202, refreshed.text
    run_jobs(ledger, runtime, later)
    actuals = client.get(f"/v1/jobs/{refreshed.json()['job_id']}").json()["result"]
    evaluation_job = client.post(
        "/v1/jobs",
        json={
            "kind": "evaluation",
            "key": "check-later",
            "run_id": run_id,
            "actuals_snapshot_id": actuals["source_snapshot_ids"][0],
        },
    )
    assert evaluation_job.status_code == 202, evaluation_job.text
    run_jobs(ledger, runtime, later)
    job = client.get(f"/v1/jobs/{evaluation_job.json()['job_id']}").json()
    assert job["state"] == "completed", job
    evaluation = client.get(f"/v1/evaluations/{job['result']['evaluation_id']}")
    assert evaluation.json()["status"] == "evaluated"
    # The stored run keeps all four periods; only the two unstarted are scored.
    assert len(ledger.get_run(run_id).results["model"].timestamps) == 4
