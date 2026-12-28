"""The four file guarantees hold on the real operating system running the tests."""

import os
import subprocess
import sys

import pytest

from forecast_anything.contracts import DomainError
from forecast_anything.downloads import write_exclusive
from forecast_anything.local_services import local_lock
from forecast_anything.platform_files import (
    is_private,
    open_without_links,
    restrict_to_owner,
)
from forecast_anything.workspace_config import create_workspace

WINDOWS = sys.platform == "win32"
windows_only = pytest.mark.skipif(not WINDOWS, reason="Windows access lists")


def _read(path) -> bytes:
    with os.fdopen(open_without_links(path), "rb") as stream:
        return stream.read()


def test_bytes_are_read_and_written_without_newline_translation(tmp_path):
    content = b"a\r\nb\nc\x1a d"
    write_exclusive(tmp_path, "raw", ".bin", content)

    assert (tmp_path / "raw.bin").read_bytes() == content
    assert _read(tmp_path.resolve() / "raw.bin") == content


def test_a_file_behind_a_link_is_refused(tmp_path):
    real = tmp_path.resolve() / "real"
    real.mkdir()
    (real / "data.csv").write_bytes(b"x")
    link = tmp_path.resolve() / "link"
    link.symlink_to(real, target_is_directory=True)
    (tmp_path / "file-link.csv").symlink_to(real / "data.csv")

    assert _read(real / "data.csv") == b"x"
    for path in (link / "data.csv", tmp_path.resolve() / "file-link.csv"):
        with pytest.raises((OSError, ValueError)):
            open_without_links(path)


@windows_only
def test_a_file_behind_a_junction_is_refused(tmp_path):
    import _winapi

    real = tmp_path.resolve() / "real"
    real.mkdir()
    (real / "data.csv").write_bytes(b"x")
    junction = tmp_path.resolve() / "junction"
    _winapi.CreateJunction(str(real), str(junction))

    with pytest.raises((OSError, ValueError)):
        open_without_links(junction / "data.csv")


def test_a_lock_held_by_another_process_is_refused_until_it_dies(tmp_path):
    lock = tmp_path / "held.lock"
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys, time\n"
            "from pathlib import Path\n"
            "from forecast_anything.local_services import local_lock\n"
            "with local_lock(Path(sys.argv[1]), 'busy'):\n"
            "    print('held', flush=True)\n"
            "    time.sleep(60)\n",
            str(lock),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(DomainError, match="busy"), local_lock(lock, "busy"):
            pass
    finally:
        holder.kill()
        holder.wait(timeout=10)
        holder.stdout.close()
    # Windows releases a dead process's lock shortly after it exits.
    for attempt in range(100):
        try:
            with local_lock(lock, "busy"):
                return
        except DomainError:
            assert attempt < 99
            __import__("time").sleep(0.05)


@windows_only
def test_workspace_token_is_private_even_inside_a_shared_folder(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    # *S-1-1-0 is Everyone, spelled so that it does not depend on the language.
    subprocess.run(
        ["icacls", str(shared), "/grant", "*S-1-1-0:(OI)(CI)R"],
        check=True,
        capture_output=True,
    )
    (shared / "open.txt").write_text("x")
    assert not is_private(shared / "open.txt")

    config = create_workspace(shared / "workspace", tmp_path, 8095)

    assert is_private(config)
    assert is_private(config.parent)
    assert is_private(config.parent / "state.db")


@windows_only
def test_restricting_a_file_keeps_it_readable_by_its_owner(tmp_path):
    path = tmp_path / "secret.txt"
    path.write_text("x")

    restrict_to_owner(path)

    assert is_private(path) and path.read_text() == "x"
