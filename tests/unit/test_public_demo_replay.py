"""Offline checks for the public demo replay helper: no network is ever reached."""

import importlib.util
from datetime import date
from pathlib import Path

from forecast_anything.connectors import public
from forecast_anything.connectors.public import public_source_spec
from forecast_anything.contracts import PublicSourceRequest
from forecast_anything.sources.profiling import _observations_from_rows

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "public_demo_series.py"
ROWS = [{"date": f"2026-01-{day:02}", "value": 100 + day} for day in range(1, 11)]


def load_script():
    spec = importlib.util.spec_from_file_location("public_demo_series", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_replayed_rows_map_exactly_like_the_product_connector(monkeypatch):
    module = load_script()

    def no_network(url):
        raise AssertionError(f"replay must not request {url}")

    monkeypatch.setattr(public, "fetch_json", no_network)
    spec = public_source_spec(
        PublicSourceRequest(
            source_id="npm_react",
            provider="npm_downloads",
            target="react",
            start=date(2026, 1, 1),
        )
    )
    replayed = module.replay_observations(spec, ROWS)
    assert replayed == _observations_from_rows(spec, ROWS)
    assert len(replayed) == len(ROWS)


def test_protocol_history_windows_match_the_pre_registration():
    module = load_script()
    npm = module.spec_for("npm_react", "npm_downloads", "react")
    pypi = module.spec_for("pypi_requests", "pypi_downloads", "requests")
    assert '"start":"2024-12-01"' in npm.location
    assert '"start":null' in pypi.location
