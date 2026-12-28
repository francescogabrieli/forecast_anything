"""The Claude Desktop extension is generated from pyproject and the essential profile."""

import json
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

from forecast_anything.mcp_adapter.catalog import ESSENTIAL, PROFILES

ROOT = Path(__file__).resolve().parents[2]


def _build(out_dir: Path) -> Path:
    subprocess.run(
        [sys.executable, "scripts/build_mcpb.py", "--out-dir", str(out_dir)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    return out_dir / f"forecast-anything-{version}.mcpb"


def _manifest(bundle: Path) -> dict:
    with zipfile.ZipFile(bundle) as archive:
        return json.loads(archive.read("manifest.json"))


def test_bundle_is_named_after_the_package_version(tmp_path):
    bundle = _build(tmp_path)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]

    assert bundle.name == f"forecast-anything-{version}.mcpb"
    assert _manifest(bundle)["version"] == version


def test_manifest_tools_equal_the_model_visible_essential_profile(tmp_path):
    manifest = _manifest(_build(tmp_path))

    names = [tool["name"] for tool in manifest["tools"]]
    assert names == [tool.name for tool in PROFILES["essential"] if tool.model_visible]
    assert set(names) == set(ESSENTIAL)
    assert len(names) == len(set(names))
    # The app-only save tool is hidden from the assistant, so the bundle omits it.
    assert "save_receipt_image" not in names


def test_bundle_holds_manifest_icon_and_license_at_its_root(tmp_path):
    bundle = _build(tmp_path)

    with zipfile.ZipFile(bundle) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
    assert {"manifest.json", "icon.png", "LICENSE"} <= names
    assert manifest["icon"] == "icon.png"
    assert manifest["name"] == "forecast-anything"
    assert manifest["display_name"] == "Forecast Anything"
    assert manifest["license"] == "Apache-2.0"


def test_server_starts_the_installed_adapter_at_its_default_paths(tmp_path):
    manifest = _manifest(_build(tmp_path))
    server = manifest["server"]

    assert server["type"] == "binary"
    # Claude Desktop expands ${HOME} in mcp_config but not inside user_config
    # defaults, which reached the command as the literal text "${HOME}/...".
    assert server["mcp_config"]["command"] == "${HOME}/.local/bin/forecast-anything"
    assert server["mcp_config"]["args"][:3] == [
        "mcp",
        "--config",
        "${HOME}/Library/Application Support/Forecast Anything/config.json",
    ]
    assert "user_config" not in manifest
    assert manifest["compatibility"]["platforms"] == ["darwin", "win32"]
    windows = server["mcp_config"]["platform_overrides"]["win32"]
    assert windows["command"] == "${HOME}/.local/bin/forecast-anything.exe"
    assert windows["args"][2] == ("${HOME}/AppData/Local/Forecast Anything/config.json")
    assert windows["args"][3:] == server["mcp_config"]["args"][3:]


def test_bundle_contains_no_python_package_or_weights(tmp_path):
    bundle = _build(tmp_path)

    with zipfile.ZipFile(bundle) as archive:
        names = archive.namelist()
    assert not [
        name for name in names if name.endswith((".py", ".whl", ".safetensors"))
    ]
