"""Registration of the stdio MCP entry with Claude Code and Claude Desktop."""

import json
import sys
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from forecast_anything.cli_arguments import build_parser
from forecast_anything.contracts import DomainError
from forecast_anything.mcp_clients import (
    check_client,
    client_snippet,
    register_claude_code,
    register_claude_desktop,
    register_client,
)

EXECUTABLE = Path("/runtime/bin/forecast-anything")
CONFIG = Path("/workspace/config.json")
ARGS = ["mcp", "--config", str(CONFIG)]


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    path = tmp_path / "Claude" / "claude_desktop_config.json"
    monkeypatch.setenv("FORECAST_ANYTHING_CLAUDE_DESKTOP_CONFIG", str(path))
    return path


def test_desktop_adds_entry_and_preserves_other_settings(desktop):
    desktop.parent.mkdir()
    desktop.write_text(
        json.dumps(
            {"preferences": {"x": 1}, "mcpServers": {"other": {"command": "/o"}}}
        )
    )
    desktop.chmod(0o640)
    assert register_claude_desktop("fa", EXECUTABLE, CONFIG) == "added"
    document = json.loads(desktop.read_text())
    assert document["preferences"] == {"x": 1}
    assert document["mcpServers"]["other"] == {"command": "/o"}
    assert document["mcpServers"]["fa"] == {"command": str(EXECUTABLE), "args": ARGS}
    assert sys.platform == "win32" or desktop.stat().st_mode & 0o777 == 0o640
    assert register_claude_desktop("fa", EXECUTABLE, CONFIG) == "existing"


def test_desktop_creates_missing_config_privately(desktop):
    assert register_claude_desktop("fa", EXECUTABLE, CONFIG) == "added"
    assert sys.platform == "win32" or desktop.stat().st_mode & 0o777 == 0o600
    assert list(desktop.parent.glob(".fa-*")) == []


def test_desktop_never_overwrites_a_different_entry(desktop):
    desktop.parent.mkdir()
    original = {"mcpServers": {"fa": {"command": "/elsewhere", "args": ARGS}}}
    desktop.write_text(json.dumps(original))
    with pytest.raises(DomainError, match="mcp_entry_conflict"):
        register_claude_desktop("fa", EXECUTABLE, CONFIG)
    assert json.loads(desktop.read_text()) == original


def test_desktop_rejects_unreadable_config(desktop):
    desktop.parent.mkdir()
    desktop.write_text("{not json")
    with pytest.raises(DomainError, match="claude_desktop_config_unreadable"):
        check_client("claude-desktop", None, "fa", EXECUTABLE, CONFIG)
    assert desktop.read_text() == "{not json"


def test_claude_code_reads_state_and_adds_with_cli(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    state = tmp_path / ".claude.json"
    state.write_text(json.dumps({"mcpServers": {}}))
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("forecast_anything.mcp_clients.subprocess.run", run)
    assert register_claude_code("/claude", "fa", EXECUTABLE, CONFIG) == "added"
    assert calls[0][:6] == ["/claude", "mcp", "add-json", "--scope", "user", "fa"]
    assert json.loads(calls[0][6]) == {
        "type": "stdio",
        "command": str(EXECUTABLE),
        "args": ARGS,
    }
    entry = {"type": "stdio", "command": str(EXECUTABLE), "args": ARGS}
    state.write_text(json.dumps({"mcpServers": {"fa": entry}}))
    assert register_claude_code("/claude", "fa", EXECUTABLE, CONFIG) == "existing"
    assert len(calls) == 1
    entry["env"] = {"TOKEN": "x"}
    state.write_text(json.dumps({"mcpServers": {"fa": entry}}))
    with pytest.raises(DomainError, match="mcp_entry_conflict"):
        check_client("claude-code", "/claude", "fa", EXECUTABLE, CONFIG)


def test_claude_code_reports_failed_cli(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(
        "forecast_anything.mcp_clients.subprocess.run",
        lambda command, **kwargs: CompletedProcess(command, 1, "", "boom"),
    )
    with pytest.raises(DomainError, match="claude_code_mcp_add_failed"):
        register_claude_code("/claude", "fa", EXECUTABLE, CONFIG)


def test_none_client_prints_a_generic_entry():
    assert register_client("none", None, "fa", EXECUTABLE, CONFIG) == "printed"
    assert client_snippet("fa", EXECUTABLE, CONFIG) == {
        "mcpServers": {"fa": {"command": str(EXECUTABLE), "args": ARGS}}
    }


def test_invalid_names_are_rejected_for_every_client():
    for client in ("codex", "claude-code", "claude-desktop", "none"):
        with pytest.raises(DomainError, match="invalid_mcp_name"):
            check_client(client, "/bin", "bad name!", EXECUTABLE, CONFIG)


def test_setup_flags_keep_codex_aliases():
    parser = build_parser(("28m", "123m"))
    args = parser.parse_args(["setup", "--codex-bin", "/c", "--codex-name", "n"])
    assert (args.client, args.client_bin, args.mcp_name) == ("codex", "/c", "n")
    args = parser.parse_args(["setup", "--client", "claude-desktop"])
    assert args.client == "claude-desktop"
