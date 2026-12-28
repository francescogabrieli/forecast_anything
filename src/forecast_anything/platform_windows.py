"""Win32 calls behind ``platform_files`` and the local supervisor.

Imported only on Windows. Every handle and pointer is typed, because an
untyped ctypes call truncates them on 64-bit Windows.
"""

from __future__ import annotations

import ctypes
import errno
import os
import re
import signal
import socket
import subprocess
from ctypes import wintypes
from functools import cache
from pathlib import Path

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

_INVALID_HANDLE = ctypes.c_void_p(-1).value
_GENERIC_READ = 0x80000000
_SHARE_ALL = 0x1 | 0x2 | 0x4
_OPEN_EXISTING = 3
_ATTRIBUTE_NORMAL = 0x80

_SE_FILE_OBJECT = 1
_DACL = 0x4
_PROTECTED_DACL = 0x80000000
_TOKEN_QUERY = 0x8
_TOKEN_USER = 1
_SYSTEM = "S-1-5-18"
_ADMINISTRATORS = "S-1-5-32-544"
# CREATOR OWNER and OWNER RIGHTS only ever stand for the file's own owner.
_OWNER_PLACEHOLDERS = {"S-1-3-0", "S-1-3-4"}

_JOB_EXTENDED_LIMITS = 9
_KILL_ON_JOB_CLOSE = 0x2000

# Windows also answers "access denied" for a port that another process holds
# exclusively or that the system reserved.
PORT_TAKEN = frozenset({errno.WSAEADDRINUSE, errno.WSAEACCES})
EXCLUSIVE_BIND = socket.SO_EXCLUSIVEADDRUSE
# Ctrl+Break is the only stop request one Windows process can send another.
BREAK_SIGNAL = signal.SIGBREAK
# A group of its own, so a stop request reaches that child and no other.
NEW_PROCESS_GROUP = subprocess.CREATE_NEW_PROCESS_GROUP


def try_lock(fd: int) -> bool:
    """Lock the first byte without waiting; the OS frees it on process death."""
    import msvcrt

    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError as error:
        if error.errno in {errno.EACCES, errno.EDEADLOCK}:
            return False
        raise
    return True


def request_stop(child: subprocess.Popen) -> None:
    """Ask a child to exit; the caller kills it if it does not."""
    try:
        child.send_signal(signal.CTRL_BREAK_EVENT)
    except OSError:
        # No shared console, as under a logon task: there is nothing gentler.
        child.terminate()


def _declare(library, name, restype, *argtypes):
    function = getattr(library, name)
    function.restype, function.argtypes = restype, argtypes
    return function


_create_file = _declare(
    _kernel32,
    "CreateFileW",
    wintypes.HANDLE,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
)
_close_handle = _declare(_kernel32, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
_final_path = _declare(
    _kernel32,
    "GetFinalPathNameByHandleW",
    wintypes.DWORD,
    wintypes.HANDLE,
    wintypes.LPWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
)
_long_path = _declare(
    _kernel32,
    "GetLongPathNameW",
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    wintypes.DWORD,
)
_local_free = _declare(_kernel32, "LocalFree", ctypes.c_void_p, ctypes.c_void_p)
_current_process = _declare(_kernel32, "GetCurrentProcess", wintypes.HANDLE)
_create_job = _declare(
    _kernel32, "CreateJobObjectW", wintypes.HANDLE, ctypes.c_void_p, wintypes.LPCWSTR
)
_set_job = _declare(
    _kernel32,
    "SetInformationJobObject",
    wintypes.BOOL,
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
)
_assign_job = _declare(
    _kernel32,
    "AssignProcessToJobObject",
    wintypes.BOOL,
    wintypes.HANDLE,
    wintypes.HANDLE,
)
_open_token = _declare(
    _advapi32,
    "OpenProcessToken",
    wintypes.BOOL,
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
)
_token_information = _declare(
    _advapi32,
    "GetTokenInformation",
    wintypes.BOOL,
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)
_sid_to_string = _declare(
    _advapi32,
    "ConvertSidToStringSidW",
    wintypes.BOOL,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_void_p),
)
_string_to_sid = _declare(
    _advapi32,
    "ConvertStringSidToSidW",
    wintypes.BOOL,
    wintypes.LPCWSTR,
    ctypes.POINTER(ctypes.c_void_p),
)
_sddl_to_descriptor = _declare(
    _advapi32,
    "ConvertStringSecurityDescriptorToSecurityDescriptorW",
    wintypes.BOOL,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.c_void_p,
)
_descriptor_to_sddl = _declare(
    _advapi32,
    "ConvertSecurityDescriptorToStringSecurityDescriptorW",
    wintypes.BOOL,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.c_void_p,
)
_descriptor_dacl = _declare(
    _advapi32,
    "GetSecurityDescriptorDacl",
    wintypes.BOOL,
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.BOOL),
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(wintypes.BOOL),
)
_set_security = _declare(
    _advapi32,
    "SetNamedSecurityInfoW",
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.c_int,
    wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
)
_get_security = _declare(
    _advapi32,
    "GetNamedSecurityInfoW",
    wintypes.DWORD,
    wintypes.LPCWSTR,
    ctypes.c_int,
    wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_void_p),
)


def _check(succeeded) -> None:
    if not succeeded:
        raise ctypes.WinError(ctypes.get_last_error())


def _plain_path(text: str) -> str:
    """One spelling of a path, without the ``\\\\?\\`` prefixes."""
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[8:]
    elif text.startswith("\\\\?\\"):
        text = text[4:]
    return os.path.normcase(os.path.normpath(text))


def _grow(call) -> str:
    """Run a call that returns the buffer size it needs when the buffer is short."""
    size = 512
    while True:
        buffer = ctypes.create_unicode_buffer(size)
        length = call(buffer, size)
        _check(length)
        if length < size:
            return buffer.value
        size = length + 1


def open_without_links(path: Path) -> int:
    """Open ``path`` and prove from the open handle that nothing redirected it.

    Windows has no ``dir_fd``, so the check runs the other way round: open the
    file, then ask where that very handle points. A symbolic link or junction
    anywhere in the path gives a different answer. Cloud placeholders, such as
    OneDrive files, are reparse points that do not move the file and still open.
    """
    import msvcrt

    handle = _create_file(
        str(path),
        _GENERIC_READ,
        _SHARE_ALL,
        None,
        _OPEN_EXISTING,
        _ATTRIBUTE_NORMAL,
        None,
    )
    if handle == _INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        actual = _grow(lambda buffer, size: _final_path(handle, buffer, size, 0))
        # Expand 8.3 short names; this does not follow links.
        wanted = _grow(lambda buffer, size: _long_path(str(path), buffer, size))
        if _plain_path(actual) != _plain_path(wanted):
            raise ValueError("path goes through a link")
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        _close_handle(handle)
        raise


def _take_string(pointer: ctypes.c_void_p) -> str:
    try:
        return ctypes.wstring_at(pointer)
    finally:
        _local_free(pointer)


def _canonical_sid(name: str) -> str:
    """``S-1-...`` for a SID string or an SDDL alias such as ``SY``."""
    sid = ctypes.c_void_p()
    _check(_string_to_sid(name, ctypes.byref(sid)))
    try:
        text = ctypes.c_void_p()
        _check(_sid_to_string(sid, ctypes.byref(text)))
        return _take_string(text)
    finally:
        _local_free(sid)


@cache
def current_user_sid() -> str:
    token = wintypes.HANDLE()
    _check(_open_token(_current_process(), _TOKEN_QUERY, ctypes.byref(token)))
    try:
        needed = wintypes.DWORD()
        _token_information(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
        buffer = ctypes.create_string_buffer(needed.value)
        _check(
            _token_information(token, _TOKEN_USER, buffer, needed, ctypes.byref(needed))
        )
        # TOKEN_USER starts with a pointer to the SID stored in the same buffer.
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        text = ctypes.c_void_p()
        _check(_sid_to_string(sid, ctypes.byref(text)))
        return _take_string(text)
    finally:
        _close_handle(token)


def restrict_to_owner(path: Path) -> None:
    """Replace the access list: this user and the system, nothing inherited."""
    inherit = "OICI" if os.path.isdir(path) else ""
    sddl = "D:P" + "".join(
        f"(A;{inherit};FA;;;{sid})" for sid in (current_user_sid(), _SYSTEM)
    )
    descriptor = ctypes.c_void_p()
    _check(_sddl_to_descriptor(sddl, 1, ctypes.byref(descriptor), None))
    try:
        present, defaulted = wintypes.BOOL(), wintypes.BOOL()
        dacl = ctypes.c_void_p()
        _check(
            _descriptor_dacl(
                descriptor,
                ctypes.byref(present),
                ctypes.byref(dacl),
                ctypes.byref(defaulted),
            )
        )
        status = _set_security(
            str(path),
            _SE_FILE_OBJECT,
            _DACL | _PROTECTED_DACL,
            None,
            None,
            dacl,
            None,
        )
        if status:
            raise ctypes.WinError(status)
    finally:
        _local_free(descriptor)


def access_entries(path: Path) -> list[tuple[str, str]]:
    """The access list as (entry type, SID) pairs; ``A`` allows, ``D`` denies."""
    descriptor = ctypes.c_void_p()
    status = _get_security(
        str(path),
        _SE_FILE_OBJECT,
        _DACL,
        None,
        None,
        None,
        None,
        ctypes.byref(descriptor),
    )
    if status:
        raise ctypes.WinError(status)
    try:
        text = ctypes.c_void_p()
        _check(_descriptor_to_sddl(descriptor, 1, _DACL, ctypes.byref(text), None))
        sddl = _take_string(text)
    finally:
        _local_free(descriptor)
    return [
        (fields[0], _canonical_sid(fields[5]))
        for fields in (ace.split(";") for ace in re.findall(r"\(([^)]*)\)", sddl))
    ]


def is_private(path: Path) -> bool:
    """No one besides this user, the system and administrators is allowed in."""
    trusted = {current_user_sid(), _SYSTEM, _ADMINISTRATORS, *_OWNER_PLACEHOLDERS}
    entries = access_entries(path)
    return bool(entries) and all(
        sid in trusted for kind, sid in entries if kind.endswith("A")
    )


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


@cache
def contain_descendants() -> int:
    """Make every process started from now on die when this one does.

    Windows leaves children running when their parent is killed. A job that
    holds this process is inherited by its children, and closing its only
    handle, which the OS does on any exit, ends them all.
    """
    job = _create_job(None, None)
    _check(job)
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
    _check(
        _set_job(job, _JOB_EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits))
    )
    _check(_assign_job(job, _current_process()))
    return job
