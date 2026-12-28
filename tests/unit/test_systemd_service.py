"""systemd --user unit for Linux workspaces, with systemctl simulated."""

import sys
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from forecast_anything.contracts import DomainError
from forecast_anything.workspace_config import create_workspace

EXECUTABLE = Path("/opt/fa/bin/forecast-anything")
# systemd units hold POSIX paths.
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Linux only")


class FakeSystemd:
    def __init__(self):
        self.calls = []
        self.active = False

    def __call__(self, command, **kwargs):
        assert command[:2] == ["systemctl", "--user"]
        args = command[2:]
        self.calls.append(args)
        if args[0] == "show":
            state = "active" if self.active else "inactive"
            pid = "4242" if self.active else "0"
            return CompletedProcess(
                command, 0, f"ActiveState={state}\nMainPID={pid}\n", ""
            )
        if args[:2] == ["enable", "--now"]:
            self.active = True
        if args[:2] == ["disable", "--now"]:
            self.active = False
        return CompletedProcess(command, 0, "", "")


@pytest.fixture
def service(monkeypatch, tmp_path):
    from forecast_anything import service_systemd

    monkeypatch.setattr(service_systemd.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    fake = FakeSystemd()
    monkeypatch.setattr(service_systemd.subprocess, "run", fake)
    monkeypatch.setattr(
        service_systemd, "diagnose_workspace", lambda config, **kw: {"ready": True}
    )
    config = create_workspace(tmp_path / "workspace", tmp_path, 8093)
    return service_systemd.SystemdUserService(config, EXECUTABLE), fake


def test_install_writes_a_unit_and_reuses_an_identical_one(service):
    unit, fake = service
    unit.install()
    text = unit.unit.read_text()
    assert unit.unit.name.startswith("forecast-anything-")
    assert f'ExecStart="{EXECUTABLE}" "up" "--config"' in text
    assert '"--verify-model"' in text
    assert 'Environment="HF_HUB_OFFLINE=1"' in text
    assert "Restart=always" in text and "WantedBy=default.target" in text
    assert ["daemon-reload"] in fake.calls
    unit.install()
    assert fake.calls.count(["daemon-reload"]) == 1


def test_a_different_unit_is_never_replaced(service):
    unit, _ = service
    unit.unit.parent.mkdir(parents=True)
    unit.unit.write_text("[Service]\nExecStart=/somewhere/else\n")
    with pytest.raises(DomainError, match="service_definition_conflict"):
        unit.install()
    assert unit.unit.read_text() == "[Service]\nExecStart=/somewhere/else\n"


def test_lifecycle_start_status_stop_remove(service):
    unit, fake = service
    report = unit.run("install")
    assert report["service"] == {
        "label": unit.label,
        "installed": True,
        "loaded": False,
    }
    assert unit.run("start")["service"]["loaded"] is True
    assert ["enable", "--now", unit.unit_name] in fake.calls
    assert unit.run("stop")["service"]["loaded"] is False
    assert ["disable", "--now", unit.unit_name] in fake.calls
    unit.run("remove")
    assert not unit.unit.exists()


def test_start_requires_an_installed_unit(service):
    unit, _ = service
    with pytest.raises(DomainError, match="service_not_installed"):
        unit.start()


def test_paths_are_escaped_for_systemd(service, tmp_path):
    from forecast_anything.service_systemd import _plain, _quote

    assert _quote('/a "b"/c\\d') == '"/a \\"b\\"/c\\\\d"'
    assert _quote("/opt/100%/$HOME", command=True) == '"/opt/100%%/$$HOME"'
    assert _plain("/data/50% off") == "/data/50%% off"
    with pytest.raises(DomainError):
        _quote("bad\nvalue")
    unit, _ = service
    unit.install()
    text = unit.unit.read_text()
    assert f"WorkingDirectory={unit.config_path.parent}\n" in text


def test_other_platforms_are_refused(monkeypatch, tmp_path):
    from forecast_anything import service_systemd

    monkeypatch.setattr(service_systemd.sys, "platform", "win32")
    config = create_workspace(tmp_path / "workspace", tmp_path, 8094)
    with pytest.raises(DomainError, match="systemd_user_service_required"):
        service_systemd.SystemdUserService(config, EXECUTABLE)


def test_platform_factory_and_default_workspace(monkeypatch, tmp_path):
    from forecast_anything import setup_local

    monkeypatch.setattr(setup_local.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert setup_local.default_workspace() == tmp_path / "data" / "forecast-anything"
    monkeypatch.setattr(setup_local.sys, "platform", "freebsd14")
    with pytest.raises(DomainError, match="login_service_unsupported"):
        setup_local.user_service(tmp_path / "config.json", EXECUTABLE)
