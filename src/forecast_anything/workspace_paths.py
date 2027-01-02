"""Where the default workspace and the client registration lock live."""

import os
import sys
from pathlib import Path

from .platform_files import make_private_directory


def default_workspace() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Forecast Anything"
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local"
        return Path(local) / "Forecast Anything"
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(base).expanduser() / "forecast-anything"


def client_lock(client: str) -> Path:
    """One lock for each client's configuration, shared by every workspace."""
    if client == "codex":
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        lock = home / ".forecast-anything-setup.lock"
    else:
        lock = default_workspace() / ".mcp-setup.lock"
    make_private_directory(lock.parent)
    return lock
