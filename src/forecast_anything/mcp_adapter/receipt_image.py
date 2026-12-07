"""Save a receipt PNG drawn by the MCP view into the user's Downloads folder.

The view calls this app-only tool when its host cannot download a file itself.
Hosts hide the tool from the assistant through `_meta.ui.visibility`. The tool
never touches the core API: it validates the image, then creates one new file
with a fixed name inside the Downloads folder.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import os
import re
import struct
import zlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import StringConstraints

from ..contracts import Contract
from .config import McpConfigError
from .dispatch import ToolContext
from .protocol import Tool

MAX_IMAGE_BYTES = 8 * 1024 * 1024
# Four base64 characters carry three bytes, so this is the longest encoding of
# MAX_IMAGE_BYTES. The transport was measured to accept a request this large.
_MAX_BASE64_CHARS = 4 * ((MAX_IMAGE_BYTES + 2) // 3)
_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Starts with a letter or digit, then letters, digits, "_", ".", "~" or "-".
# No path separator and no leading dot, so "..", "." and "a/b" never match.
_RECORD_ID = r"^[A-Za-z0-9][A-Za-z0-9_.~-]{0,127}$"
_BASE64 = r"^[A-Za-z0-9+/]*={0,2}$"
_MAX_NAME_ATTEMPTS = 1000


class SaveReceiptArguments(Contract):
    kind: Literal["run", "question", "report"]
    record_id: Annotated[str, StringConstraints(pattern=_RECORD_ID)]
    png_base64: Annotated[
        str, StringConstraints(max_length=_MAX_BASE64_CHARS, pattern=_BASE64)
    ]


# A label, never a path: the home fallback must not echo the account name.
FolderLabel = Literal["Downloads", "home folder"]


class SavedReceipt(Contract):
    file_name: str
    folder: FolderLabel


def downloads_folder(home: Path | None = None) -> tuple[Path, FolderLabel]:
    """The Downloads folder, or the home folder when Downloads is missing."""
    base = Path.home() if home is None else home
    downloads = base / "Downloads"
    if downloads.is_dir():
        return downloads.resolve(), "Downloads"
    return base.resolve(), "home folder"


def _file_base(kind: str, record_id: str) -> str:
    short = re.sub(r"[^A-Za-z0-9_-]", "", record_id)[:12] or "record"
    return f"forecast-anything-{kind}-{short}"


def _decode(text: str) -> bytes:
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise McpConfigError("invalid_image") from None
    if len(data) > MAX_IMAGE_BYTES:
        raise McpConfigError("image_too_large")
    return data


def _invalid() -> McpConfigError:
    return McpConfigError("invalid_image")


def _validate_png(data: bytes) -> None:
    """Accept only bytes that parse as PNG chunks: signature, CRCs, IHDR first, IEND last."""
    if not data.startswith(_SIGNATURE):
        raise _invalid()
    offset = len(_SIGNATURE)
    index = 0
    seen_data = False
    while True:
        if offset + 12 > len(data):
            raise _invalid()
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        chunk_type = data[offset + 4 : offset + 8]
        body_end = offset + 8 + length
        if length > 0x7FFFFFFF or body_end + 4 > len(data):
            raise _invalid()
        if not all(65 <= byte <= 90 or 97 <= byte <= 122 for byte in chunk_type):
            raise _invalid()
        body = data[offset + 8 : body_end]
        (crc,) = struct.unpack(">I", data[body_end : body_end + 4])
        if zlib.crc32(chunk_type + body) != crc:
            raise _invalid()
        if index == 0:
            if chunk_type != b"IHDR" or length != 13:
                raise _invalid()
            width, height = struct.unpack(">II", body[:8])
            if width == 0 or height == 0:
                raise _invalid()
        elif chunk_type == b"IHDR":
            raise _invalid()
        if chunk_type == b"IDAT":
            seen_data = True
        index += 1
        offset = body_end + 4
        if chunk_type == b"IEND":
            # Nothing may follow IEND, and an image needs at least one IDAT.
            if length != 0 or offset != len(data) or not seen_data:
                raise _invalid()
            return


def _create_exclusive(folder: Path, base: str) -> tuple[int, str]:
    """Create the first free name, never following a link and never overwriting."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for attempt in range(1, _MAX_NAME_ATTEMPTS + 1):
        name = f"{base}.png" if attempt == 1 else f"{base}-{attempt}.png"
        try:
            return os.open(folder / name, flags, 0o600), name
        except FileExistsError:
            continue
    raise McpConfigError("name_unavailable")


def save_receipt_image(
    arguments: SaveReceiptArguments, folder: Path, label: FolderLabel
) -> SavedReceipt:
    data = _decode(arguments.png_base64)
    _validate_png(data)
    fd, name = _create_exclusive(
        folder, _file_base(arguments.kind, arguments.record_id)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except OSError:
        # Remove the partial file we created; never touch anything else.
        with contextlib.suppress(OSError):
            os.unlink(folder / name)
        raise McpConfigError("save_failed") from None
    return SavedReceipt(file_name=name, folder=label)


async def delegate(context: ToolContext, name: str, arguments):
    if name != "save_receipt_image" or not isinstance(arguments, SaveReceiptArguments):
        raise McpConfigError("unknown_tool")
    folder, label = downloads_folder()
    try:
        return save_receipt_image(arguments, folder, label)
    except OSError:
        raise McpConfigError("save_failed") from None


TOOLS = (
    Tool(
        "save_receipt_image",
        SaveReceiptArguments,
        SavedReceipt,
        "Save a receipt PNG drawn by the Forecast Anything view into the Downloads folder. Only that view calls it, so the assistant does not see it.",
        mutating=True,
        visibility=("app",),
    ),
)
