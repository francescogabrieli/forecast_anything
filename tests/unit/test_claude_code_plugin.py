"""The Claude Code plugin matches the package version, the launcher and the MCP catalog."""

import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from forecast_anything.mcp_adapter.catalog import CATALOG

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "packaging" / "claude-code-plugin" / "forecast-anything"
LAUNCHER = PLUGIN / "scripts" / "start-mcp.sh"
SKILL = PLUGIN / "skills" / "forecast-anything" / "SKILL.md"
# Backticked snake_case words such as `get_job` or `interval_coverage`.
BACKTICKED_NAME = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")
# The first word of every catalog tool, so a name like `get_forecast_summary` is
# checked even when the skill invents it. Field names such as `interval_coverage`
# do not start with one of these words.
TOOL_VERBS = {name.split("_", 1)[0] for name in CATALOG}


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _run_launcher(tmp_path: Path, uname: str, *, installed: bool = True):
    """Run the launcher with a fake HOME, a fake uname and a fake forecast-anything."""
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    argv_file = tmp_path / "argv.txt"
    _write_executable(fake_bin / "uname", f"#!/bin/sh\necho {uname}\n")
    if installed:
        _write_executable(
            home / ".local" / "bin" / "forecast-anything",
            f'#!/bin/sh\nprintf "%s\\n" "$@" > "{argv_file}"\n',
        )
    result = subprocess.run(
        ["sh", str(LAUNCHER)],
        env={"HOME": str(home), "PATH": f"{fake_bin}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    return result, home, argv_file


def test_plugin_version_equals_the_package_version():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    manifest = _json(PLUGIN / ".claude-plugin" / "plugin.json")

    assert manifest["name"] == "forecast-anything"
    assert manifest["version"] == pyproject["project"]["version"]
    assert (PLUGIN / manifest["icon"]).is_file()


def test_marketplace_lists_the_plugin_directory_under_the_same_name():
    marketplace = _json(ROOT / ".claude-plugin" / "marketplace.json")
    [entry] = [p for p in marketplace["plugins"] if p["name"] == "forecast-anything"]

    assert marketplace["name"] == "forecast-anything"
    assert entry["source"].startswith("./")
    assert (ROOT / entry["source"]).resolve() == PLUGIN.resolve()
    assert _json(PLUGIN / ".claude-plugin" / "plugin.json")["name"] == entry["name"]


def test_mcp_server_is_named_forecast_anything_and_runs_the_launcher():
    servers = _json(PLUGIN / ".mcp.json")["mcpServers"]

    assert list(servers) == ["forecast-anything"]
    [script] = servers["forecast-anything"]["args"]
    assert script.replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)) == str(LAUNCHER)


@pytest.mark.parametrize(
    ("uname", "config"),
    [
        ("Darwin", "Library/Application Support/Forecast Anything/config.json"),
        ("Linux", ".local/share/forecast-anything/config.json"),
    ],
)
def test_launcher_starts_the_installed_command_with_the_default_config(
    tmp_path, uname, config
):
    result, home, argv_file = _run_launcher(tmp_path, uname)

    assert result.returncode == 0, result.stderr
    assert argv_file.read_text(encoding="utf-8").splitlines() == [
        "mcp",
        "--config",
        f"{home}/{config}",
    ]


def test_launcher_names_the_install_command_when_forecast_anything_is_missing(
    tmp_path,
):
    result, _, _ = _run_launcher(tmp_path, "Darwin", installed=False)

    assert result.returncode != 0
    assert 'uv tool install "forecast-anything[mcp]"' in result.stderr


def test_skill_names_only_tools_in_the_mcp_catalog():
    text = SKILL.read_text(encoding="utf-8")
    named = {
        name
        for name in BACKTICKED_NAME.findall(text)
        if name.split("_", 1)[0] in TOOL_VERBS
    }

    assert {"get_job", "submit_backtest", "summarize_backtest"} <= named
    unknown = sorted(named - set(CATALOG))
    assert not unknown, f"SKILL.md names tools missing from the MCP catalog: {unknown}"
