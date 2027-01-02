"""Client registration and the installed command as Windows names them."""

import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from forecast_anything import cli_service, mcp_clients
from forecast_anything.contracts import DomainError

EXECUTABLE = Path("/tools/forecast-anything.exe")


@pytest.fixture
def windows(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_clients.sys, "platform", "win32")
    monkeypatch.setattr(mcp_clients, "WINDOWS", True)
    monkeypatch.delenv("FORECAST_ANYTHING_CLAUDE_DESKTOP_CONFIG", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    return tmp_path


def test_desktop_config_is_in_roaming_app_data(windows):
    assert mcp_clients.claude_desktop_config() == (
        windows / "roaming" / "Claude" / "claude_desktop_config.json"
    )


def test_the_packaged_desktop_app_reads_its_private_copy(windows):
    package = windows / "local/Packages/Claude_abc123/LocalCache/Roaming/Claude"
    package.mkdir(parents=True)

    assert mcp_clients.claude_desktop_config() == (
        package / "claude_desktop_config.json"
    )


def test_desktop_config_with_a_byte_order_mark_is_kept(windows):
    path = mcp_clients.claude_desktop_config()
    path.parent.mkdir(parents=True)
    path.write_bytes(b'\xef\xbb\xbf{"name": "Jos\xc3\xa9"}')

    mcp_clients.register_claude_desktop("fa", EXECUTABLE, windows / "config.json")

    assert json.loads(path.read_text(encoding="utf-8"))["name"] == "José"


def test_an_npm_batch_file_is_never_given_json(windows, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(windows))
    calls = []
    monkeypatch.setattr(
        mcp_clients.subprocess,
        "run",
        lambda command, **kw: calls.append(command) or CompletedProcess(command, 0),
    )
    config = windows / "Forecast Anything" / "config.json"

    mcp_clients.register_claude_code("C:/npm/claude.cmd", "fa", EXECUTABLE, config)

    assert calls[0][1:7] == ["mcp", "add", "--scope", "user", "fa", "--"]
    assert calls[0][7:] == [str(EXECUTABLE), "mcp", "--config", str(config)]


@pytest.mark.parametrize("folder", ["a&b", "100% sure", 'say "hi"'])
def test_a_path_that_cmd_would_rewrite_is_refused(windows, monkeypatch, folder):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(windows))
    monkeypatch.setattr(
        mcp_clients.subprocess, "run", lambda *a, **kw: pytest.fail("ran")
    )

    with pytest.raises(DomainError, match="unsafe_client_path"):
        mcp_clients.register_claude_code(
            "C:/npm/claude.cmd", "fa", EXECUTABLE, windows / folder / "config.json"
        )


def test_the_console_script_is_found_without_its_suffix(monkeypatch, tmp_path):
    (tmp_path / "forecast-anything.exe").write_bytes(b"")
    monkeypatch.setattr(cli_service, "WINDOWS", True)
    monkeypatch.setattr(cli_service.sys, "argv", [str(tmp_path / "forecast-anything")])

    assert cli_service._installed_executable().name == "forecast-anything.exe"

    monkeypatch.setattr(cli_service.sys, "argv", [str(tmp_path / "python")])
    with pytest.raises(DomainError, match="installed_entrypoint_required"):
        cli_service._installed_executable()
