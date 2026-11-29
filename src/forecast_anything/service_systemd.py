"""A systemd --user service with the same contract as the macOS LaunchAgent."""

import os
import subprocess
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from .contracts import DomainError
from .diagnostics import diagnose_workspace
from .local_services import local_lock, reserve_port, worker_lock
from .workspace_config import load_workspace

_CACHE_VARIABLES = (
    "HF_HOME",
    "HF_HUB_CACHE",
    "HUGGINGFACE_HUB_CACHE",
    "XDG_CACHE_HOME",
)


def _run(command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        raise DomainError("local_command_failed", {"operation": command[1]}) from None


def _plain(value: str) -> str:
    """A path for settings that take one unquoted value; % is a specifier."""
    if any(char in value for char in "\n\r\0"):
        raise DomainError("service_definition_conflict", {})
    return value.replace("%", "%%")


def _quote(value: str, *, command: bool = False) -> str:
    """Quote one ExecStart word or Environment assignment for systemd."""
    value = _plain(value).replace("\\", "\\\\").replace('"', '\\"')
    if command:
        # ExecStart expands $NAME; a literal dollar must be doubled.
        value = value.replace("$", "$$")
    return '"' + value + '"'


class SystemdUserService:
    """Runs `forecast-anything up` for one workspace in the user's systemd manager.

    Like the LaunchAgent, an existing unit with different contents is never
    replaced, start checks the port and worker lock first, and stop waits until
    both are free. User services stop at logout unless lingering is enabled.
    """

    config_path: Path
    config: dict
    executable: Path
    label: str
    unit_name: str
    unit: Path

    def __init__(self, config_path: Path, executable: Path) -> None:
        if not sys.platform.startswith("linux"):
            raise DomainError(
                "systemd_user_service_required",
                {"recovery": "Use forecast-anything up for a foreground workspace."},
            )
        self.config_path = config_path.resolve(strict=True)
        self.config = load_workspace(self.config_path)
        self.executable = executable
        identity = sha256(os.fsencode(self.config_path)).hexdigest()[:16]
        self.label = f"forecast-anything-{identity}"
        self.unit_name = self.label + ".service"
        base = Path(
            os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        ).expanduser()
        self.unit = base / "systemd" / "user" / self.unit_name

    def _systemctl(self, *args, required=True):
        result = _run(["systemctl", "--user", *map(str, args)])
        if required and result.returncode:
            raise DomainError(
                "systemctl_failed",
                {
                    "operation": args[0],
                    "recovery": "Run as the logged-in user with a systemd user manager, then inspect the workspace runtime logs.",
                },
            )
        return result

    def _contents(self) -> str:
        root = self.config_path.parent
        environment = {"HF_HUB_OFFLINE": "1", "PYTHONUNBUFFERED": "1"}
        for name in _CACHE_VARIABLES:
            if value := os.environ.get(name):
                environment[name] = str(Path(value).expanduser().resolve())
        command = [
            str(self.executable),
            "up",
            "--config",
            str(self.config_path),
            "--verify-model",
        ]
        lines = [
            "[Unit]",
            f"Description=Forecast Anything workspace {self.label}",
            "",
            "[Service]",
            "Type=simple",
            "ExecStart=" + " ".join(_quote(word, command=True) for word in command),
            "WorkingDirectory=" + _plain(str(root)),
            *(
                "Environment=" + _quote(f"{key}={value}")
                for key, value in sorted(environment.items())
            ),
            "Restart=always",
            "RestartSec=10",
            "StandardOutput=append:" + _plain(str(root / "runtime.stdout.log")),
            "StandardError=append:" + _plain(str(root / "runtime.stderr.log")),
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
        return "\n".join(lines)

    def _existing(self):
        if not self.unit.exists() and not self.unit.is_symlink():
            return None
        try:
            if self.unit.is_symlink() or self.unit.stat().st_size > 65536:
                raise ValueError
            return self.unit.read_text()
        except (OSError, ValueError, UnicodeDecodeError):
            raise DomainError(
                "service_definition_conflict",
                {
                    "recovery": "Inspect the existing systemd unit before making changes."
                },
            ) from None

    def install(self):
        existing = self._existing()
        contents = self._contents()
        if existing is not None:
            if existing != contents:
                raise DomainError(
                    "service_definition_conflict",
                    {
                        "recovery": "Use the currently installed CLI to remove the service, then rerun setup with the intended artifact and cache settings."
                    },
                )
            return
        self.unit.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", dir=self.unit.parent, delete=False, prefix=".fa-"
        ) as temporary:
            temporary.write(contents)
            temporary.flush()
            os.fsync(temporary.fileno())
        try:
            os.link(temporary.name, self.unit)
        finally:
            Path(temporary.name).unlink(missing_ok=True)
        self._systemctl("daemon-reload")

    def _job(self):
        result = self._systemctl(
            "show", self.unit_name, "--property=ActiveState,MainPID", required=False
        )
        if result.returncode:
            return False, None
        fields = dict(
            line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
        )
        active = fields.get("ActiveState") in {"active", "activating", "reloading"}
        pid = fields.get("MainPID", "0")
        return active, int(pid) if pid.isdecimal() and pid != "0" else None

    def loaded(self):
        return self._job()[0]

    def start(self):
        if self._existing() is None:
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
        self._systemctl("enable", "--now", self.unit_name)

    def stop(self):
        was_loaded = self.loaded()
        self._systemctl("disable", "--now", self.unit_name)
        if not was_loaded:
            return
        deadline = time.monotonic() + 10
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

    def inspect(self):
        installed = self._existing() is not None
        loaded, pid = self._job()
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
                    self.unit.unlink()
                    self._systemctl("daemon-reload")
            elif action == "restart":
                self.start()
            return self.inspect()
