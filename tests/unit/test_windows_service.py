"""The Windows logon task, with Task Scheduler simulated on every system."""

import json
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from forecast_anything import service_windows
from forecast_anything.contracts import DomainError
from forecast_anything.local_services import local_lock
from forecast_anything.workspace_config import create_workspace

EXECUTABLE = Path("/opt/fa/Scripts/forecast-anything.exe")


class FakeScheduler:
    """Running the task takes the supervisor lock, as the real supervisor would."""

    def __init__(self, root: Path):
        self.calls, self.task, self.root, self.held = [], None, root, None

    def __call__(self, command, **kwargs):
        assert command[0].endswith("schtasks.exe")
        action, args = command[1], command[4:]
        self.calls.append((action, *args))
        code = 0
        if action == "/Query":
            code = 0 if self.task is not None else 1
        elif action == "/Create":
            assert self.task is None
            self.task = Path(args[-1]).read_text(encoding="utf-16")
        elif action == "/Run":
            self.held = local_lock(self.root / ".supervisor.lock", "held")
            self.held.__enter__()
            (self.root / "service.pid").write_text("4242")
        elif action == "/End":
            self.release()
        elif action == "/Delete":
            self.task = None
        return CompletedProcess(command, code, "", "")

    def release(self):
        if self.held is not None:
            self.held.__exit__(None, None, None)
            self.held = None


@pytest.fixture
def service(monkeypatch, tmp_path):
    config = create_workspace(tmp_path / "work & <spaces>", tmp_path, 8093)
    fake = FakeScheduler(config.parent)
    monkeypatch.setattr(service_windows.sys, "platform", "win32")
    monkeypatch.setattr(service_windows, "_user_sid", lambda: "S-1-5-21-1")
    monkeypatch.setattr(service_windows.subprocess, "run", fake)
    monkeypatch.setattr(service_windows, "reserve_port", lambda *a: nullcontext())
    monkeypatch.setattr(service_windows.os, "kill", lambda *a: fake.release())
    monkeypatch.setattr(service_windows, "diagnose_workspace", lambda config, **kw: kw)
    monkeypatch.delenv("HF_HOME", raising=False)
    yield service_windows.WindowsTaskService(config, EXECUTABLE), fake
    fake.release()


def test_install_registers_a_disabled_logon_task_for_this_user(service):
    task, fake = service
    task.install()

    assert "<LogonTrigger>" in fake.task
    assert "<UserId>S-1-5-21-1</UserId>" in fake.task
    assert "<RunLevel>LeastPrivilege</RunLevel>" in fake.task
    assert "<Enabled>false</Enabled>" in fake.task
    assert "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in fake.task
    assert "work &amp; &lt;spaces&gt;" in fake.task
    assert "pythonw.exe</Command>" in fake.task
    record = json.loads(task.record.read_text(encoding="utf-8"))
    assert record["arguments"][-2:] == ["--verify-model", "--service"]
    assert record["environment"]["HF_HUB_OFFLINE"] == "1"
    task.install()
    assert sum(call[0] == "/Create" for call in fake.calls) == 1


def test_lifecycle_start_status_stop_remove(service):
    task, fake = service
    assert task.run("install")["service"] == {
        "label": task.label,
        "installed": True,
        "loaded": False,
    }
    started = task.run("start")
    assert started["service"]["loaded"] is True
    assert started["expected_supervisor_pid"] == 4242
    assert task.run("stop")["service"]["loaded"] is False
    assert ("/Change", "/DISABLE") in fake.calls
    task.run("remove")
    assert fake.task is None
    assert not task.record.exists()
    assert not (task.root / "service.pid").exists()


def test_an_existing_task_or_record_is_never_replaced(service):
    task, fake = service
    fake.task = "someone else's task"
    with pytest.raises(DomainError, match="service_definition_conflict"):
        task.install()
    assert fake.task == "someone else's task"

    fake.task = None
    task.record.write_text('{"command": "other", "arguments": [], "environment": {}}')
    with pytest.raises(DomainError, match="service_definition_conflict"):
        task.install()


def test_start_requires_an_installed_task(service):
    task, _ = service
    with pytest.raises(DomainError, match="service_not_installed"):
        task.start()


def test_a_task_that_never_runs_is_reported_and_disabled(service, monkeypatch):
    task, fake = service
    task.install()
    monkeypatch.setattr(service_windows, "START_SECONDS", 0)
    monkeypatch.setattr(fake, "release", lambda: None)
    original = fake.__call__

    def never_runs(command, **kwargs):
        if command[1] == "/Run":
            fake.calls.append(("/Run",))
            return CompletedProcess(command, 0, "", "")
        return original(command, **kwargs)

    monkeypatch.setattr(service_windows.subprocess, "run", never_runs)
    with pytest.raises(DomainError, match="service_start_timeout"):
        task.start()
    assert fake.calls[-1] == ("/Change", "/DISABLE")


def test_an_unexpected_variable_in_the_record_is_refused(service):
    task, _ = service
    task.install()
    record = json.loads(task.record.read_text(encoding="utf-8"))
    record["environment"]["PYTHONPATH"] = str(task.root)
    task.record.write_text(json.dumps(record))

    with pytest.raises(DomainError, match="service_definition_conflict"):
        task.inspect()


def test_service_mode_logs_to_files_restarts_after_a_failure_and_cleans_up(
    monkeypatch, tmp_path
):
    config = create_workspace(tmp_path / "workspace", tmp_path, 8096)
    codes = iter((1, 0))
    seen = []

    def run_services(db, host, port, **options):
        seen.append((config.parent / "service.pid").exists())
        print("from the supervisor")
        return next(codes)

    monkeypatch.setattr(service_windows, "run_services", run_services)
    monkeypatch.setattr(service_windows.time, "sleep", lambda _: None)
    before = sys.stdout

    assert service_windows.run_service_mode(config, verify_model=False) == 0

    assert seen == [True, True]
    assert sys.stdout is before
    assert not (config.parent / "service.pid").exists()
    log = (config.parent / "runtime.stdout.log").read_text(encoding="utf-8")
    assert log.count("from the supervisor") == 2


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job objects")
def test_killing_the_supervisor_takes_its_children_with_it(tmp_path):
    code = (
        "import subprocess, sys, time\n"
        "from forecast_anything.platform_windows import contain_descendants\n"
        "contain_descendants()\n"
        "child = subprocess.Popen([sys.executable, '-c',\n"
        "    'import socket, sys, time; s = socket.socket(); s.bind((\"127.0.0.1\", 0));'\n"
        "    's.listen(); print(s.getsockname()[1], flush=True); time.sleep(60)'])\n"
        "time.sleep(60)\n"
    )
    parent = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True
    )
    port = int(parent.stdout.readline())
    parent.kill()
    parent.wait(timeout=10)
    parent.stdout.close()

    import socket
    import time

    for attempt in range(100):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(("127.0.0.1", port))
                return
            except OSError:
                assert attempt < 99, "the grandchild still holds its port"
        time.sleep(0.1)
