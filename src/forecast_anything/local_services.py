"""Own the local API socket and supervise the API and worker subprocesses."""

import errno
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

from .contracts import DomainError
from .platform_files import WINDOWS, open_lock_file, try_lock
from .store import Ledger

DEFAULT_PORT = 8000
PORT_CANDIDATES = 20
if WINDOWS:
    from . import platform_windows

    _PORT_TAKEN = {errno.EADDRINUSE} | platform_windows.PORT_TAKEN
    _STOP_SIGNALS: tuple[int, ...] = (
        signal.SIGTERM,
        signal.SIGINT,
        platform_windows.BREAK_SIGNAL,
    )
else:
    _PORT_TAKEN = {errno.EADDRINUSE}
    _STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


def _spawn(command, env, output, **options):
    if output is not None:
        options["stdout"], options["stderr"] = output
    if WINDOWS:
        options["creationflags"] = platform_windows.NEW_PROCESS_GROUP
    return subprocess.Popen(command, env=env, **options)


def _request_stop(child) -> None:
    if WINDOWS:
        platform_windows.request_stop(child)
    else:
        child.terminate()


@contextmanager
def local_lock(path: Path, busy_code: str):
    """A stable inode allows the OS to release ownership even on process death."""
    with os.fdopen(open_lock_file(path), "rb") as lock:
        if not try_lock(lock.fileno()):
            raise DomainError(busy_code, {})
        yield


def worker_lock(db: Path):
    path = db.resolve()
    if path.exists() and path.stat().st_nlink != 1:
        raise DomainError("ledger_hardlink_unsupported", {})
    return local_lock(
        path.with_name(path.name + ".worker.lock"), "worker_already_running"
    )


def reserve_port(host: str, port: int) -> socket.socket:
    if not 0 <= port <= 65535:
        raise DomainError(
            "invalid_port", {"recovery": "Choose a port between 1 and 65535."}
        )
    listener = socket.socket()
    try:
        # SO_REUSEADDR on Windows would let another process take over the port.
        option = platform_windows.EXCLUSIVE_BIND if WINDOWS else socket.SO_REUSEADDR
        listener.setsockopt(socket.SOL_SOCKET, option, 1)
        listener.bind((host, port))
        # Windows cannot hand this socket to the API, so listening here would only
        # queue connections that closing it then resets.
        if not WINDOWS:
            listener.listen()
    except OSError as error:
        listener.close()
        if error.errno in _PORT_TAKEN:
            raise DomainError(
                "port_in_use",
                {
                    "port": port,
                    "recovery": "Stop the process using this port, or rerun setup with --port and a free one.",
                },
            ) from None
        raise
    return listener


def available_port(host: str, port: int | None) -> int:
    """The requested port if it is free, or the first free one from the default."""
    if port is not None:
        reserve_port(host, port).close()
        return port
    for candidate in range(DEFAULT_PORT, DEFAULT_PORT + PORT_CANDIDATES):
        try:
            reserve_port(host, candidate).close()
        except DomainError as error:
            if error.code != "port_in_use":
                raise
        else:
            return candidate
    raise DomainError(
        "port_in_use",
        {"port": DEFAULT_PORT, "recovery": "Rerun setup with --port and a free one."},
    )


def run_services(
    db: Path,
    host: str,
    port: int,
    *,
    verify_model: bool = False,
    output: tuple | None = None,
) -> int:
    """Run the API and worker until a stop signal or a child's failure."""
    if WINDOWS:
        platform_windows.contain_descendants()
    children = []
    stopped = False

    def stop_on_signal(signum, frame):
        nonlocal stopped
        stopped = True

    previous = {
        signum: signal.signal(signum, stop_on_signal) for signum in _STOP_SIGNALS
    }
    try:
        base = [sys.executable, "-m", "forecast_anything.cli"]
        env = {
            **os.environ,
            "FORECAST_ANYTHING_SUPERVISOR_ID": uuid4().hex,
            "FORECAST_ANYTHING_SUPERVISOR_PID": str(os.getpid()),
            "PYTHONUTF8": "1",
        }
        serve = [*base, "serve", "--db", str(db)]
        with reserve_port(host, port) as listener:
            with worker_lock(db):
                Ledger(db)
            if stopped:
                return 0
            if not WINDOWS:
                fd = listener.fileno()
                api = _spawn(
                    [*serve, "--socket-fd", str(fd)], env, output, pass_fds=(fd,)
                )
                children.append(api)
        if WINDOWS:
            # Windows cannot hand a descriptor to a child, so the API binds the
            # port itself, exclusively, once this check has released it.
            api = _spawn([*serve, "--host", host, "--port", str(port)], env, output)
            children.append(api)
        worker = [*base, "worker", "--db", str(db)]
        if verify_model:
            worker.append("--verify-model")
        if stopped:
            return 0
        worker_process = _spawn(worker, env, output)
        children.append(worker_process)
        while not stopped:
            api_code = api.poll()
            if api_code is not None:
                print(
                    f"API stopped (exit {api_code}); stopping services.",
                    file=sys.stderr,
                )
                return 1
            worker_code = worker_process.poll()
            if worker_code is not None:
                if worker_code != 124:
                    print(
                        f"worker stopped (exit {worker_code}); stopping services.",
                        file=sys.stderr,
                    )
                    return 1
                print(
                    "worker reached its execution deadline; restarting worker.",
                    file=sys.stderr,
                )
                time.sleep(1)
                if stopped:
                    break
                worker_process = _spawn(worker, env, output)
                children.append(worker_process)
            time.sleep(0.2)
        return 0
    except OSError as error:
        print(f"Could not start local services: {error}", file=sys.stderr)
        return 1
    finally:
        # Signals request a stop without interrupting child creation or teardown.
        try:
            for child in children:
                if child.poll() is None:
                    with suppress(ProcessLookupError):
                        _request_stop(child)
            for child in children:
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        finally:
            for signum, handler in previous.items():
                signal.signal(signum, handler)
