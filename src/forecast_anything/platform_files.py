"""File primitives that differ between POSIX and Windows.

The core needs four guarantees from the operating system: read a file without
following a link out of an approved folder, hold a lock that is released when
its process dies, keep private files private, and never translate bytes. This
module imports nothing from the package, so every layer may use it.
"""

from __future__ import annotations

import errno
import os
import stat
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"

# Windows opens descriptors in text mode unless told otherwise, and has neither
# flag on the other side: each one is zero where it does not exist.
O_BINARY = getattr(os, "O_BINARY", 0)
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def use_utf8_output() -> None:
    """Windows pipes default to a code page that cannot print every series name."""
    if not WINDOWS:
        return
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def open_without_links(path: Path) -> int:
    """A read-only descriptor for ``path`` when no part of it is a link.

    ``path`` must already be absolute and free of ``.`` and ``..``. Raises
    OSError or ValueError when it cannot be opened that way. The caller closes
    the descriptor and checks that it is a regular file.
    """
    if WINDOWS:
        from .platform_windows import open_without_links as open_windows

        return open_windows(path)
    return _open_posix(path)


def _open_posix(path: Path) -> int:
    """Open each resolved path component without following replacement symlinks."""
    parts = path.parts
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", directory_flags)
    try:
        for part in parts[1:-1]:
            next_fd = os.open(part, directory_flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
        )
    finally:
        os.close(fd)


def is_link(path: Path) -> bool:
    """A symbolic link or, on Windows, a directory junction."""
    return os.path.islink(path) or os.path.isjunction(path)


def open_lock_file(path: Path) -> int:
    """Open a stable lock file that is never a link to another file."""
    if is_link(path):
        raise OSError(errno.ELOOP, "lock file is a link", str(path))
    return os.open(path, os.O_CREAT | os.O_RDWR | O_NOFOLLOW | O_BINARY, 0o600)


def try_lock(fd: int) -> bool:
    """Take an exclusive lock without waiting; the OS frees it on process death."""
    if WINDOWS:
        from .platform_windows import try_lock as try_lock_windows

        return try_lock_windows(fd)
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def make_private_directory(path: Path) -> None:
    """Create ``path`` for this user only; leave an existing folder as it is."""
    created = not path.exists()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if created:
        restrict_to_owner(path)


def restrict_to_owner(path: Path) -> None:
    """Make a file or folder readable only by the current user.

    POSIX callers already create private files with their mode, so this only
    does work on Windows, where modes are ignored and an access list is needed.
    """
    if WINDOWS:
        from .platform_windows import restrict_to_owner as restrict_windows

        restrict_windows(path)


def is_private(path: Path) -> bool:
    """Only the current user (and the system, on Windows) can read ``path``."""
    if WINDOWS:
        from .platform_windows import is_private as private_windows

        return private_windows(path)
    return not stat.S_IMODE(path.stat().st_mode) & 0o077
