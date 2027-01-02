"""The Claude Code plugin matches the package version, the launcher and the MCP catalog."""

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from forecast_anything.cli_arguments import build_parser
from forecast_anything.mcp_adapter.catalog import CATALOG
from forecast_anything.providers.configuration import TIMESTRAL_MODELS

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "packaging" / "claude-code-plugin" / "forecast-anything"
LAUNCHER = PLUGIN / "scripts" / "start-mcp.sh"
SETUP_SKILL = PLUGIN / "skills" / "setup" / "SKILL.md"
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
    # A shell script with CRLF endings does not run, on any system.
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


CONFIGS = {
    "Darwin": "Library/Application Support/Forecast Anything/config.json",
    "Linux": ".local/share/forecast-anything/config.json",
}


def _run_launcher(
    tmp_path: Path, uname: str, *, installed: bool = True, set_up: bool = True
):
    """Run the launcher with a fake HOME, a fake uname and a fake forecast-anything."""
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    argv_file = tmp_path / "argv.txt"
    _write_executable(fake_bin / "uname", f"#!/bin/sh\necho {uname}\n")
    if set_up:
        config = home / CONFIGS[uname]
        config.parent.mkdir(parents=True)
        config.write_text("{}", encoding="utf-8")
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


def _server_command() -> list[str]:
    server = _json(PLUGIN / ".mcp.json")["mcpServers"]["forecast-anything"]
    return [
        server["command"],
        *(a.replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)) for a in server["args"]),
    ]


def test_mcp_server_is_named_forecast_anything_and_runs_the_launcher():
    assert list(_json(PLUGIN / ".mcp.json")["mcpServers"]) == ["forecast-anything"]
    command = _server_command()
    assert command[:3] == ["git", "-c", "alias.forecast-anything=!sh"]
    assert Path(command[-1]) == LAUNCHER


def test_the_configured_command_starts_the_installed_program(tmp_path):
    """Run .mcp.json as written, with the real git, on the system under test."""
    home = tmp_path / "home"
    for relative in (*CONFIGS.values(), "AppData/Local/Forecast Anything/config.json"):
        (home / relative).parent.mkdir(parents=True, exist_ok=True)
        (home / relative).write_text("{}", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    # Git's sh runs a script by its first line, on Windows too.
    _write_executable(
        fake_bin / "forecast-anything",
        '#!/bin/sh\nread line\nprintf "%s %s" "$1" "$line"\n',
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
    }
    env.pop("XDG_DATA_HOME", None)

    result = subprocess.run(
        _server_command(),
        env=env,
        cwd=tmp_path,
        # Bytes: the adapter's messages must reach the program unchanged.
        input=b"request\n",
        capture_output=True,
        check=False,
    )

    # Standard input and output pass straight through, and nothing else is printed.
    assert result.stdout == b"mcp request", result.stderr


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="fake POSIX PATH")


@posix_only
@pytest.mark.parametrize(("uname", "config"), CONFIGS.items())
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


@posix_only
def test_launcher_names_the_install_command_when_forecast_anything_is_missing(
    tmp_path,
):
    result, _, _ = _run_launcher(tmp_path, "Darwin", installed=False)

    assert result.returncode != 0
    assert 'uv tool install --python 3.12 "forecast-anything[mcp]"' in result.stderr
    assert "/forecast-anything:setup" in result.stderr


@posix_only
@pytest.mark.parametrize("uname", CONFIGS)
def test_launcher_names_setup_when_the_workspace_is_missing(tmp_path, uname):
    result, _, argv_file = _run_launcher(tmp_path, uname, set_up=False)

    assert result.returncode != 0
    assert "/forecast-anything:setup" in result.stderr
    assert not argv_file.exists()


def test_the_plugin_never_installs_or_downloads_by_itself():
    """The plugin directory blocks plugins whose own commands fetch code."""
    assert list(_json(PLUGIN / ".mcp.json")["mcpServers"]["forecast-anything"]) == [
        "command",
        "args",
    ]
    commands = [
        line.strip()
        for line in LAUNCHER.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith(("#", "echo "))
    ]
    for word in ("uvx", "uv ", "pip", "curl", "wget", "git "):
        assert not [line for line in commands if word in line]
    for skill in PLUGIN.glob("skills/*/SKILL.md"):
        # "!`command`" runs when the skill loads, before anyone agreed to it.
        assert "!`" not in skill.read_text(encoding="utf-8")
    assert not (PLUGIN / "hooks").exists()


def test_the_setup_skill_asks_before_the_commands_it_documents():
    text = SETUP_SKILL.read_text(encoding="utf-8")
    consent = text.index("wait for a clear yes")

    assert (
        text.index('uv tool install --python 3.12 "forecast-anything[mcp]"') > consent
    )
    assert text.index("setup --client none --prepare-model") > consent
    assert "Modified MIT" in text
    options = build_parser(TIMESTRAL_MODELS).parse_args(
        ["setup", "--client", "none", "--prepare-model"]
    )
    assert options.client == "none" and options.prepare_model


def test_the_plugin_readme_meets_the_directory_minimum():
    text = (PLUGIN / "README.md").read_text(encoding="utf-8")
    prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)

    assert len(prose.split()) >= 40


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
