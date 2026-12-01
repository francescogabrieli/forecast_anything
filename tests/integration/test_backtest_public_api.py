"""A named public series can be backtested through the job API, offline."""

from datetime import datetime, timedelta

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
            {
                "day": f"{first + timedelta(days=n)}",
                "downloads": 100 + (n % 7) * 5 + n // 7,
            }
            for n in range(count)
        ]
    }


def test_public_series_backtest_reports_the_skipped_lead(tmp_path, monkeypatch):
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
    )
    assert registration.status_code == 201, registration.text
    worker = Worker(runtime, JobQueue(ledger))
    worker.run_due(T)
    registered = client.get(f"/v1/jobs/{registration.json()['job_id']}").json()
    assert registered["state"] == "completed", registered

    submitted = client.post(
        "/v1/jobs",
        json={
            "kind": "backtest",
            "key": "public-evidence",
            "source_id": "react",
            "selection": {
                "provider": "seasonal_naive",
                "horizon": 2,
                "options": {"period": 7},
            },
        },
    )
    assert submitted.status_code == 202, submitted.text
    job_id = submitted.json()["job_id"]
    worker.run_due(T)
    job = client.get(f"/v1/jobs/{job_id}").json()
    assert job["state"] == "completed", job

    report = client.get(f"/v1/backtests/{job_id}").json()
    assert report["status"] == "completed"
    assert any("Skipped periods" in text for text in report["assumptions"])
    origins = client.get(f"/v1/backtests/{job_id}/origins?limit=50").json()["origins"]
    assert origins
    for origin in origins:
        nominal = datetime.fromisoformat(origin["nominal_origin"])
        assert datetime.fromisoformat(origin["issuance_time"]) == nominal + timedelta(
            days=2
        )
        assert datetime.fromisoformat(origin["target_start"]) == nominal + timedelta(
            days=3
        )
    summary = client.get(f"/v1/backtests/{job_id}/presentation").json()["summary"]
    assert summary["scored_lead_steps"] == [3]
