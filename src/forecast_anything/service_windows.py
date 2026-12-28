"""A per-user Task Scheduler task with the same contract as the macOS LaunchAgent.

The task only starts the supervisor at logon. Windows has no service manager
for a single user that restarts, sets variables or keeps logs, so the
supervisor does that itself in service mode (``up --service``): it reads its
environment from ``service.json``, appends to the runtime logs, restarts after a
failure and holds a lock that says whether it is running.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from hashlib import sha256
from html import escape
from pathlib import Path

from .contracts import DomainError
from .diagnostics import diagnose_workspace
from .local_services import local_lock, reserve_port, run_services, worker_lock
from .platform_files import is_link, restrict_to_owner
from .workspace_config import load_workspace

_CACHE_VARIABLES = (
    "HF_HOME",
    "HF_HUB_CACHE",
    "HUGGINGFACE_HUB_CACHE",
    "XDG_CACHE_HOME",
)
_FIXED_ENVIRONMENT = {"HF_HUB_OFFLINE": "1", "PYTHONUNBUFFERED": "1"}
RECORD_NAME = "service.json"
PID_NAME = "service.pid"
LOCK_NAME = ".supervisor.lock"
RESTART_SECONDS = 10
START_SECONDS = 20
STOP_SECONDS = 10

_TASK = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{description}</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>false</Enabled>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{command}</Command>
      <Arguments>{arguments}</Arguments>
      <WorkingDirectory>{directory}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _run(command):
    try:
        return subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        raise DomainError("local_command_failed", {"operation": command[1]}) from None


def _user_sid() -> str:
    from .platform_windows import current_user_sid

    return current_user_sid()


def _schtasks_path() -> str:
    # The full path, so that nothing earlier on PATH can stand in for it.
    root = os.environ.get("SYSTEMROOT") or r"C:\Windows"
    return os.path.join(root, "System32", "schtasks.exe")


class WindowsTaskService:
    """Runs `forecast-anything up` for one workspace from a logon task."""

    config_path: Path
    config: dict
    executable: Path
    label: str
    root: Path
    record: Path

    def __init__(self, config_path: Path, executable: Path) -> None:
        if sys.platform != "win32":
            raise DomainError(
                "windows_task_service_required",
                {"recovery": "Use forecast-anything up for a foreground workspace."},
            )
        self.config_path = config_path.resolve(strict=True)
        self.config = load_workspace(self.config_path)
        self.executable = executable
        identity = sha256(os.fsencode(self.config_path)).hexdigest()[:16]
        self.label = f"forecast-anything-{identity}"
        self.root = self.config_path.parent
        self.record = self.root / RECORD_NAME

    def _schtasks(self, action, *args, required=True):
        result = _run([_schtasks_path(), action, "/TN", self.label, *map(str, args)])
        if required and result.returncode:
            raise DomainError(
                "task_scheduler_failed",
                {
                    "operation": action.lstrip("/").lower(),
                    "recovery": "Run as the signed-in Windows user and check Task Scheduler for this task.",
                },
            )
        return result.returncode == 0

    def _registered(self) -> bool:
        return self._schtasks("/Query", required=False)

    def _contents(self) -> dict:
        environment = dict(_FIXED_ENVIRONMENT)
        for name in _CACHE_VARIABLES:
            if value := os.environ.get(name):
                environment[name] = str(Path(value).expanduser().resolve())
        return {
            # pythonw has no console window; it stays next to the tool's python.
            "command": str(Path(sys.executable).with_name("pythonw.exe")),
            "arguments": [
                "-m",
                "forecast_anything.cli",
                "up",
                "--config",
                str(self.config_path),
                "--verify-model",
                "--service",
            ],
            "environment": environment,
        }

    def _existing(self):
        if not self.record.exists() and not is_link(self.record):
            return None
        try:
            contents = _read_record(self.record)
            expected = self._contents()
            if any(contents[key] != expected[key] for key in ("command", "arguments")):
                raise ValueError
            return contents
        except (OSError, ValueError):
            raise DomainError(
                "service_definition_conflict",
                {
                    "recovery": "Inspect the existing service.json before making changes."
                },
            ) from None

    def _task_xml(self, contents: dict) -> str:
        values = {
            "description": f"Forecast Anything workspace {self.label}",
            "user": _user_sid(),
            "command": contents["command"],
            "arguments": subprocess.list2cmdline(contents["arguments"]),
            "directory": str(self.root),
        }
        return _TASK.format(
            **{key: escape(value, quote=False) for key, value in values.items()}
        )

    def install(self):
        existing = self._existing()
        contents = self._contents()
        registered = self._registered()
        if existing is not None and existing != contents:
            raise DomainError(
                "service_definition_conflict",
                {
                    "recovery": "Use the currently installed CLI to remove the service, then rerun setup with the intended artifact and cache settings."
                },
            )
        if registered:
            if existing is None:
                raise DomainError(
                    "service_definition_conflict",
                    {"recovery": "Inspect the registered task before installing."},
                )
            return
        self.record.write_text(json.dumps(contents, indent=2), encoding="utf-8")
        restrict_to_owner(self.record)
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            definition = Path(folder) / "task.xml"
            definition.write_text(self._task_xml(contents), encoding="utf-16")
            try:
                # Without /F an existing task is never replaced.
                self._schtasks("/Create", "/XML", definition)
            except DomainError:
                self.record.unlink(missing_ok=True)
                raise

    def loaded(self) -> bool:
        """The supervisor holds its lock for as long as it runs."""
        try:
            with local_lock(self.root / LOCK_NAME, "supervisor_running"):
                return False
        except DomainError:
            return True

    def _pid(self):
        if not self.loaded():
            return None
        try:
            text = (self.root / PID_NAME).read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            return None
        return int(text) if text.isdecimal() else None

    def start(self):
        if self._existing() is None or not self._registered():
            raise DomainError(
                "service_not_installed",
                {"recovery": "Run service install or setup first."},
            )
        if self.loaded():
            return
        with (
            worker_lock(Path(self.config["db"])),
            reserve_port("127.0.0.1", self.config["port"]),
        ):
            pass
        self._schtasks("/Change", "/ENABLE")
        self._schtasks("/Run")
        deadline = time.monotonic() + START_SECONDS
        while not self.loaded():
            if time.monotonic() >= deadline:
                self._schtasks("/Change", "/DISABLE", required=False)
                raise DomainError(
                    "service_start_timeout",
                    {
                        "recovery": "Task Scheduler starts this task only in a signed-in desktop session. Check the workspace runtime logs, or use forecast-anything up."
                    },
                )
            time.sleep(0.2)

    def stop(self):
        was_loaded = self.loaded()
        if self._registered():
            self._schtasks("/Change", "/DISABLE")
            self._schtasks("/End", required=False)
        if not was_loaded:
            return
        if pid := self._pid():
            # Windows ends the process at once; its job ends the API and worker.
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + STOP_SECONDS
        while True:
            if not self.loaded():
                try:
                    with (
                        worker_lock(Path(self.config["db"])),
                        reserve_port("127.0.0.1", self.config["port"]),
                    ):
                        return
                except DomainError as error:
                    if error.code not in {"worker_already_running", "port_in_use"}:
                        raise
            if time.monotonic() >= deadline:
                raise DomainError(
                    "service_stop_timeout",
                    {
                        "recovery": "Check the service logs and wait for the API and worker to exit before restarting."
                    },
                )
            time.sleep(0.1)

    def remove(self):
        if self._registered():
            self._schtasks("/Delete", "/F")
        for name in (RECORD_NAME, PID_NAME, LOCK_NAME):
            (self.root / name).unlink(missing_ok=True)

    def inspect(self):
        installed = self._existing() is not None and self._registered()
        loaded, pid = self.loaded(), self._pid()
        return {
            "service": {"label": self.label, "installed": installed, "loaded": loaded},
            **diagnose_workspace(
                self.config, expected_supervisor_pid=pid if installed and pid else 0
            ),
        }

    def run(self, action):
        if action == "status":
            return self.inspect()
        with local_lock(self.config_path.with_name(".service.lock"), "service_busy"):
            existing = self._existing()
            if action == "install":
                self.install()
            elif action == "start":
                self.start()
            elif action in {"stop", "restart", "remove"} and existing is not None:
                self.stop()
                if action == "restart":
                    self.start()
                elif action == "remove":
                    self.remove()
            elif action == "restart":
                self.start()
            return self.inspect()


def _read_record(path: Path) -> dict:
    """The stored service definition, with only the variables setup may write."""
    if is_link(path) or path.stat().st_size > 65536:
        raise ValueError
    contents = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(contents, dict) or set(contents) != {
        "command",
        "arguments",
        "environment",
    }:
        raise ValueError
    environment = contents["environment"]
    if not isinstance(environment, dict) or any(
        not isinstance(value, str)
        or (
            value != _FIXED_ENVIRONMENT.get(key)
            and not (key in _CACHE_VARIABLES and Path(value).is_absolute())
        )
        for key, value in environment.items()
    ):
        raise ValueError
    return contents


@contextlib.contextmanager
def _supervisor_lock(root: Path):
    """Wait out a status check, which takes the lock for an instant."""
    for attempt in range(20):
        lock = local_lock(root / LOCK_NAME, "supervisor_running")
        try:
            lock.__enter__()
        except DomainError:
            if attempt == 19:
                raise
            time.sleep(0.1)
            continue
        try:
            yield
        finally:
            lock.__exit__(None, None, None)
        return


def run_service_mode(config_path: Path, *, verify_model: bool) -> int:
    """The supervisor as the logon task runs it: no console, so logs go to files."""
    root = config_path.resolve().parent
    logs = [
        (root / name).open("a", encoding="utf-8", buffering=1)
        for name in ("runtime.stdout.log", "runtime.stderr.log")
    ]
    previous = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = logs
    try:
        config = load_workspace(config_path)
        record = root / RECORD_NAME
        if record.exists():
            os.environ.update(_read_record(record)["environment"])
        with _supervisor_lock(root):
            (root / PID_NAME).write_text(str(os.getpid()), encoding="ascii")
            try:
                while True:
                    try:
                        code = run_services(
                            Path(config["db"]),
                            "127.0.0.1",
                            config["port"],
                            verify_model=verify_model,
                            output=tuple(logs),
                        )
                    except DomainError as error:
                        print(error.model_dump_json(), file=sys.stderr)
                        code = 2
                    if code == 0:
                        return 0
                    time.sleep(RESTART_SECONDS)
            finally:
                (root / PID_NAME).unlink(missing_ok=True)
    except DomainError as error:
        print(error.model_dump_json(), file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f"Could not start the service: {error}", file=sys.stderr)
        return 2
    finally:
        sys.stdout, sys.stderr = previous
        for log in logs:
            log.close()
