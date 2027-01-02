"""Approved CSV folders shown to the assistant, and short locations."""

import json
from pathlib import Path

import pytest
from mcp_client_fixtures import config_module
from mcp_client_fixtures import operator_env as operator_env

from forecast_anything.contracts import SourceSpec
from forecast_anything.mcp_adapter import csv_folders


def _spec(location):
    return SourceSpec(
        source_id="sales",
        kind="csv",
        location=location,
        refresh_seconds=60,
        mapping={"value": "amount"},
    )


@pytest.fixture
def home(monkeypatch, tmp_path):
    home = tmp_path / "home" / "giulia"
    root = home / "Forecast" / "sources"
    (root / "2026").mkdir(parents=True)
    (root / "vendite.csv").write_text("data,pezzi\n")
    (root / "2026" / "incassi.CSV").write_text("data,eur\n")
    (root / ".hidden.csv").write_text("x\n")
    (root / "notes.txt").write_text("x\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Path.home() on Windows.
    monkeypatch.setenv("FORECAST_ANYTHING_MCP_CSV_ROOTS", json.dumps([str(root)]))
    return root


def test_folders_hide_the_home_path_and_list_csv_files(home):
    (listed,) = csv_folders.folders([home])
    assert listed == {
        "folder": "~/Forecast/sources",
        "files": ["vendite.csv", "2026/incassi.CSV"],
        "files_truncated": False,
    }
    assert "giulia" not in json.dumps(listed)


def test_folder_outside_home_shows_only_its_name(home, tmp_path, monkeypatch):
    root = tmp_path / "shared"
    root.mkdir()
    (root / "sales.csv").write_text("a\n")
    assert csv_folders.folders([root])[0]["folder"] == ".../shared"
    monkeypatch.setenv(
        "FORECAST_ANYTHING_MCP_CSV_ROOTS", json.dumps([str(home), str(root)])
    )
    config = config_module().McpConfig.from_env()
    validated = config.validate_csv(_spec(".../shared/sales.csv"))
    assert validated.location == str((root / "sales.csv").resolve())


def test_file_list_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(csv_folders, "MAX_FILES", 3)
    for index in range(5):
        (tmp_path / f"f{index}.csv").write_text("a\n")
    (listed,) = csv_folders.folders([tmp_path])
    assert listed["files"] == ["f0.csv", "f1.csv", "f2.csv"]
    assert listed["files_truncated"] is True


@pytest.mark.parametrize(
    "location", ["vendite.csv", "~/Forecast/sources/vendite.csv", "2026/incassi.CSV"]
)
def test_short_locations_resolve_inside_the_folder(home, location):
    config = config_module().McpConfig.from_env()
    validated = config.validate_csv(_spec(location))
    assert Path(validated.location).parent in {
        home.resolve(),
        (home / "2026").resolve(),
    }
    assert config.validate_guided_csv(_spec(location)).location == validated.location


@pytest.mark.parametrize("location", ["../outside.csv", "~/elsewhere.csv"])
def test_short_locations_cannot_leave_the_folder(home, location):
    (home.parent / "outside.csv").write_text("a\n")
    (Path.home() / "elsewhere.csv").write_text("a\n")
    module = config_module()
    config = module.McpConfig.from_env()
    with pytest.raises(module.McpConfigError) as error:
        config.validate_csv(_spec(location))
    assert error.value.code == "source_forbidden"
    assert error.value.details == {"reason": "outside_csv_folders"}


def test_relative_location_needs_a_single_folder(home, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv(
        "FORECAST_ANYTHING_MCP_CSV_ROOTS", json.dumps([str(home), str(other)])
    )
    module = config_module()
    with pytest.raises(module.McpConfigError):
        module.McpConfig.from_env().validate_csv(_spec("vendite.csv"))
