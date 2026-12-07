"""Build the Claude Desktop extension (.mcpb) for the installed forecast-anything CLI.

The version comes from pyproject.toml and the tool list from the essential MCP
profile, so neither can drift from the package. The bundle holds no Python code:
it starts the forecast-anything command that the user installed with uv.
"""

from __future__ import annotations

import argparse
import json
import tomllib
import zipfile
from pathlib import Path

from forecast_anything.mcp_adapter.catalog import PROFILES

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "packaging" / "mcpb" / "manifest.json"
# 512x512, the size Claude Desktop recommends; drawn from mcp_adapter/icon.svg.
ICON = ROOT / "packaging" / "mcpb" / "icon.png"
LICENSE = ROOT / "LICENSE"
# Fixed timestamp so rebuilding the same source gives the same bytes.
ZIP_TIME = (1980, 1, 1, 0, 0, 0)


def package_version(root: Path = ROOT) -> str:
    with (root / "pyproject.toml").open("rb") as file:
        return str(tomllib.load(file)["project"]["version"])


def build_manifest(version: str, template: Path = TEMPLATE) -> dict:
    manifest = json.loads(template.read_text(encoding="utf-8"))
    manifest["version"] = version
    # Names only: the first sentence of a catalog description reads badly out of
    # context, and the server sends full descriptions when a client connects.
    # App-only tools are hidden from the assistant, so the manifest omits them.
    manifest["tools"] = [
        {"name": tool.name} for tool in PROFILES["essential"] if tool.model_visible
    ]
    return manifest


def build_bundle(out_dir: Path) -> Path:
    version = package_version()
    manifest = build_manifest(version)
    manifest_bytes = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"forecast-anything-{version}.mcpb"
    entries = (
        ("LICENSE", LICENSE.read_bytes()),
        ("icon.png", ICON.read_bytes()),
        ("manifest.json", manifest_bytes),
    )
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "dist",
        help="Directory for the .mcpb file (default: dist/)",
    )
    args = parser.parse_args(argv)
    print(build_bundle(args.out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
