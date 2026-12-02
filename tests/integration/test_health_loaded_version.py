"""Health reports the version the service loaded, not the one now on disk."""

from api_fixtures import setup

from forecast_anything.api import app as app_module


def test_health_keeps_the_version_loaded_at_start(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "runtime_version", lambda: "0.3.1")
    _, _, client = setup(tmp_path)
    # An upgrade replaces the installed files while this service keeps running.
    monkeypatch.setattr(app_module, "runtime_version", lambda: "0.3.2")
    assert client.get("/health").json()["runtime_version"] == "0.3.1"
