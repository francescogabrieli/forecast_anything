"""docs/reference.md is generated from the code and must match it."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_generated_reference_page_is_current():
    result = subprocess.run(
        [sys.executable, "scripts/export_reference.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr


def test_reference_lists_every_model_visible_tool_once():
    from forecast_anything.mcp_adapter.catalog import APP_ONLY, TOOLS

    text = (ROOT / "docs" / "reference.md").read_text()
    for tool in TOOLS:
        if tool.name in APP_ONLY:
            # Named once in the app-only note, never as a table row or a count.
            assert text.count(f"| `{tool.name}` |") == 0, tool.name
            assert text.count(f"`{tool.name}`") == 1, tool.name
            continue
        assert text.count(f"| `{tool.name}` |") == 1, tool.name
