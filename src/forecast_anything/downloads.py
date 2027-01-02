"""Receipt files in the Downloads folder: fixed names, never overwritten, never through a link.

The demo command and the MCP adapter both write receipts with these helpers.
This module imports nothing from the adapter, so the core never needs the MCP SDK.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Literal

from .platform_files import O_BINARY, O_NOFOLLOW, is_link

# A label, never a path: the home fallback must not echo the account name to an assistant.
FolderLabel = Literal["Downloads", "home folder"]
MAX_NAME_ATTEMPTS = 1000


def downloads_folder(home: Path | None = None) -> tuple[Path, FolderLabel]:
    """The Downloads folder, or the home folder when Downloads is missing."""
    base = Path.home() if home is None else home
    downloads = base / "Downloads"
    if downloads.is_dir():
        return downloads.resolve(), "Downloads"
    return base.resolve(), "home folder"


def create_exclusive(folder: Path, stem: str, suffix: str) -> tuple[int, str]:
    """Open the first free name ``stem+suffix``, then ``stem-2+suffix``, and so on.

    The file is created with O_EXCL, so an existing file or a link is never
    followed or overwritten. Raises FileExistsError when no name is free.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_NOFOLLOW | O_BINARY
    for attempt in range(1, MAX_NAME_ATTEMPTS + 1):
        name = f"{stem}{suffix}" if attempt == 1 else f"{stem}-{attempt}{suffix}"
        # Windows would follow a dangling link and create its target.
        if is_link(folder / name):
            continue
        try:
            return os.open(folder / name, flags, 0o600), name
        except FileExistsError:
            continue
    raise FileExistsError(f"no free file name for {stem}{suffix}")


def write_exclusive(folder: Path, stem: str, suffix: str, data: bytes) -> str:
    """Write ``data`` under the first free name and return that file name.

    A partial file this call created is removed when the write fails; nothing
    else is touched. Raises OSError when the file cannot be written.
    """
    fd, name = create_exclusive(folder, stem, suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(folder / name)
        raise
    return name
