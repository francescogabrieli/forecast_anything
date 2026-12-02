"""Interval coverage, per-origin forecast pages and submit-time option checks."""

import hashlib
import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from forecast_anything.api.app import create_app
from forecast_anything.contracts import (
    Capabilities,
    DomainError,
    ForecastRequest,
    ForecastResult,
    SourceSpec,
)
from forecast_anything.jobs import JobQueue
from forecast_anything.providers.baseline import SeasonalNaiveProvider
from forecast_anything.runtime import Runtime
from forecast_anything.sources.catalog import SourceCatalog
from forecast_anything.store import Ledger
from forecast_anything.worker import Worker

T = datetime(2026, 1, 20, tzinfo=UTC)
AUTH = {"Authorization": "Bearer test-token"}
PARTITIONS = ["exploration", "selection", "final"]


class BandProvider:
    """Seasonal naive shifted so its quantiles bracket the point: low <= mid <= high.

    The 0.1 and 0.9 quantiles sit at the seasonal forecast plus ``low`` and
    ``high``; the point and median sit at the midpoint, so quantiles never cross.
    """

    def capabilities(self) -> Capabilities:
        return Capabilities(
            provider_id="band_naive",
            provider_revision="1",
            representations=("point", "marginal_quantiles"),
            supports_known_future=False,
        )

    def validate_options(self, options: dict) -> None:
        unsupported = set(options) - {"period", "low", "high"}
        if unsupported:
            raise DomainError("unsupported_options", {"options": sorted(unsupported)})

    def forecast(self, request: ForecastRequest) -> ForecastResult:
        self.validate_options(request.options)
        low = request.options.get("low", -1)
        high = request.options.get("high", 1)
        base = SeasonalNaiveProvider(1).forecast(
            request.model_copy(
                update={"options": {"period": request.options.get("period", 1)}}
            )
        )
        seasonal = base.point[0]
        middle = (low + high) / 2
        point = tuple(value + middle for value in seasonal)
        return base.model_copy(
            update={
                "provider_id": "band_naive",
                "point": (point,),
                "quantiles": {
                    "0.1": (tuple(value + low for value in seasonal),),
                    "0.5": (point,),
                    "0.9": (tuple(value + high for value in seasonal),),
                },
            }
        )


def setup(tmp_path):
    path = tmp_path / "private.csv"
    path.write_text(
        "time,value\n" + "".join(f"2026-01-{i:02}, {i}\n" for i in range(1, 17))
    )
    spec = SourceSpec(
        source_id="sales",
        kind="csv",
        location=str(path),
        refresh_seconds=60,
        mapping={
            "event_time": "time",
            "available_at": "time",
            "value": "value",
            "revision": {"constant": "a"},
            "series_id": {"constant": "sales"},
            "unit": {"constant": "count"},
            "frequency": {"constant": "D"},
            "timezone": {"constant": "UTC"},
            "calendar": {"constant": "gregorian"},
            "missing_values": {"constant": [""]},
        },
    )
    ledger = Ledger(tmp_path / "state.db", clock=lambda: T)
    runtime = Runtime(
        ledger,
        {"seasonal_naive": SeasonalNaiveProvider(99), "band_naive": BandProvider()},
        {},
        lambda: T,
    )
    SourceCatalog(ledger.path).append(spec, ())
    client = TestClient(create_app(ledger, runtime, "test-token"), headers=AUTH)
    return ledger, runtime, client


def submit(client, provider, options, key=None):
    # One replay key per distinct body, so several submissions can share a test.
    if key is None:
        digest = json.dumps({"p": provider, "o": options}, sort_keys=True)
        key = "backtest-" + hashlib.sha256(digest.encode()).hexdigest()[:16]
    body = {
        "kind": "backtest",
        "key": key,
        "source_id": "sales",
        "selection": {"provider": provider, "horizon": 2, "options": options},
    }
    return client.post("/v1/jobs", json=body)


def complete(ledger, runtime, client, provider, options):
    response = submit(client, provider, options)
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    Worker(runtime, JobQueue(ledger)).run_due(T)
    job = client.get(f"/v1/jobs/{job_id}").json()
    assert job["state"] == "completed", job
    return job_id


def presentation(client, backtest_id):
    response = client.get(f"/v1/backtests/{backtest_id}/presentation")
    assert response.status_code == 200, response.text
    return response.json()["summary"]


def test_interval_coverage_counts_the_stored_band_inside_and_on_its_edges(tmp_path):
    ledger, runtime, client = setup(tmp_path)
    # The ramp is two units above its seasonal naive forecast in every cell, so a
    # band of [+1, +3] around the seasonal value brackets every actual.
    job_id = complete(
        ledger, runtime, client, "band_naive", {"period": 2, "low": 1, "high": 3}
    )
    summary = presentation(client, job_id)
    coverage = {
        item["partition"]: item for item in summary["partition_interval_coverage"]
    }
    assert list(coverage) == PARTITIONS
    final, scored = coverage["final"], summary["partitions"][2]
    assert final["interval_cells"] == scored["matched_count"] == 4
    assert final["covered_cells"] == 4
    assert final["interval_coverage"] == 1.0
    assert final["interval_coverage_reason"] is None
    for item in summary["partition_interval_coverage"]:
        if item["interval_cells"] == 0:
            assert item["interval_coverage"] is None
            assert item["interval_coverage_reason"] == "no_evaluated_origins"


def test_edge_values_count_as_inside_and_a_missing_band_counts_as_outside(tmp_path):
    ledger, runtime, client = setup(tmp_path)
    # Actual equals the upper and lower quantile exactly: both are inside.
    edge = complete(
        ledger, runtime, client, "band_naive", {"period": 2, "low": 2, "high": 2}
    )
    assert presentation(client, edge)["partition_interval_coverage"][2][
        "interval_coverage"
    ] == pytest.approx(1.0)
    # A band of [-1, 1] around the point never contains the +2 actuals.
    miss = complete(
        ledger, runtime, client, "band_naive", {"period": 2, "low": -1, "high": 1}
    )
    final = presentation(client, miss)["partition_interval_coverage"][2]
    assert (final["covered_cells"], final["interval_cells"]) == (0, 4)
    assert final["interval_coverage"] == 0.0


def test_point_only_model_reports_null_coverage_with_a_reason(tmp_path):
    ledger, runtime, client = setup(tmp_path)
    job_id = complete(ledger, runtime, client, "seasonal_naive", {"period": 2})
    final = presentation(client, job_id)["partition_interval_coverage"][2]
    assert final["interval_coverage"] is None
    assert final["interval_coverage_reason"] == "no_interval_quantiles"
    assert (final["covered_cells"], final["interval_cells"]) == (0, 0)


def test_forecast_pages_show_each_origin_and_reproduce_the_coverage(tmp_path):
    ledger, runtime, client = setup(tmp_path)
    job_id = complete(
        ledger, runtime, client, "band_naive", {"period": 2, "low": 1, "high": 3}
    )
    base = f"/v1/backtests/{job_id}/forecasts"
    first = client.get(f"{base}?partition=final&limit=1")
    assert first.status_code == 200, first.text
    page = first.json()
    assert page["origin_count"] == 2
    assert page["partition"] == "final"
    assert page["next_offset"] == 1
    assert len(page["origins"]) == 1
    origin = page["origins"][0]
    # The forecast saw up to last_observed and was issued once it was published
    # (at once for data usable immediately, later for public series).
    assert origin["last_observed"] <= origin["issuance_time"] <= origin["target_start"]
    assert origin["partition"] == "final" and origin["run_id"]
    assert origin["cells"]
    for cell in origin["cells"]:
        # The point is the midpoint of the band, which is the actual value here.
        assert cell["model_point"] == pytest.approx(cell["actual"])
        assert cell["model_median"] == pytest.approx(cell["model_point"])
        assert cell["model_q10"] == pytest.approx(cell["actual"] - 1)
        assert cell["model_q90"] == pytest.approx(cell["actual"] + 1)
        # The baseline repeats the origin's value: one or two steps behind here.
        assert round(cell["actual"] - cell["baseline_point"]) in {1, 2}
        assert cell["interval_covered"] is True

    second = client.get(f"{base}?partition=final&offset=1&limit=1").json()
    assert second["next_offset"] is None
    assert len(second["origins"]) == 1

    summary = presentation(client, job_id)
    final_summary = summary["partition_interval_coverage"][2]
    assert final_summary["interval_cells"] == 4
    covered = interval = 0
    for item in client.get(f"{base}?partition=final&limit=10").json()["origins"]:
        for cell in item["cells"]:
            interval += cell["interval_covered"] is not None
            covered += cell["interval_covered"] is True
    assert (covered, interval) == (
        final_summary["covered_cells"],
        final_summary["interval_cells"],
    )


def test_forecast_pages_validate_their_query_and_identity(tmp_path):
    ledger, runtime, client = setup(tmp_path)
    job_id = complete(ledger, runtime, client, "seasonal_naive", {"period": 2})
    base = f"/v1/backtests/{job_id}/forecasts"
    assert client.get(base + "?partition=bogus").status_code == 422
    assert client.get(base + "?limit=11").status_code == 422
    assert client.get(base + "?offset=-1").status_code == 422
    assert client.get("/v1/backtests/missing/forecasts").status_code == 404
    beyond = client.get(base + "?offset=99&limit=10").json()
    assert beyond["origins"] == [] and beyond["next_offset"] is None
    summary = presentation(client, job_id)
    evaluated = sum(item["evaluated"] for item in summary["partitions"])
    assert beyond["origin_count"] == evaluated
    seasonal = client.get(base + "?partition=final").json()
    assert all(
        cell["model_q10"] is None and cell["interval_covered"] is None
        for item in seasonal["origins"]
        for cell in item["cells"]
    )
