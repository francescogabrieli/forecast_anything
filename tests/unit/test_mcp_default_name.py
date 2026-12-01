"""The MCP entry is named plainly unless that name is taken or already in use."""

import json
from pathlib import Path

import pytest

from forecast_anything.mcp_clients import default_name, register_claude_desktop

EXECUTABLE = Path("/runtime/bin/forecast-anything")
CONFIG = Path("/workspace/config.json")
HASHED = "forecast-anything-0123456789abcdef"


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    path = tmp_path / "Claude" / "claude_desktop_config.json"
    monkeypatch.setenv("FORECAST_ANYTHING_CLAUDE_DESKTOP_CONFIG", str(path))
    return path


def name(client="claude-desktop"):
    return default_name(client, None, EXECUTABLE, CONFIG, HASHED.rsplit("-", 1)[1])


def test_a_fresh_client_gets_the_plain_name(desktop):
    assert name() == "forecast-anything"
    assert name("none") == "forecast-anything"


def test_the_plain_name_is_reused_by_the_same_workspace(desktop):
    register_claude_desktop("forecast-anything", EXECUTABLE, CONFIG)
    assert name() == "forecast-anything"


def test_a_workspace_registered_under_its_hashed_name_keeps_it(desktop):
    # Rerunning setup after an upgrade must not add a second entry.
    register_claude_desktop(HASHED, EXECUTABLE, CONFIG)
    assert name() == HASHED


def test_another_workspace_on_the_plain_name_gets_the_hashed_one(desktop):
    desktop.parent.mkdir()
    other = {"command": str(EXECUTABLE), "args": ["mcp", "--config", "/other.json"]}
    desktop.write_text(json.dumps({"mcpServers": {"forecast-anything": other}}))
    assert name() == HASHED
