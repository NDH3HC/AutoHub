"""Auto-start service against a fake Run-value backend. The real Windows startup configuration is never touched."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

from app.core import autostart
from app.core.autostart import (
    VALUE_NAME,
    AutoStartError,
    AutoStartService,
    AutoStartUnsupportedError,
    WindowsRunKeyBackend,
    validate_launch_target,
)
from app.core.resources import packaged_executable


class _FakeRunBackend:
    """Holds every Run value, including unrelated ones, so tests can prove they are never changed."""

    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values: dict[str, str] = dict(values or {})
        self.failure: Exception | None = None

    def read(self, name: str) -> str | None:
        return self.values.get(name)

    def write(self, name: str, command: str) -> None:
        if self.failure is not None:
            raise self.failure
        self.values[name] = command

    def delete(self, name: str) -> None:
        self.values.pop(name, None)


@pytest.fixture
def packaged_exe(tmp_path: Path) -> Path:
    exe = tmp_path / "AutoHub.exe"
    exe.write_bytes(b"MZ")
    return exe


def _service(backend: _FakeRunBackend, exe: Path) -> AutoStartService:
    return AutoStartService(backend, exe)


def test_enable_creates_only_autohub_entry_with_quoted_executable(packaged_exe) -> None:
    backend = _FakeRunBackend({"Other": "C:/tools/other.exe"})
    service = _service(backend, packaged_exe)

    service.enable()

    assert backend.values[VALUE_NAME] == f'"{packaged_exe}"'
    assert backend.values["Other"] == "C:/tools/other.exe"


def test_enable_twice_keeps_one_entry(packaged_exe) -> None:
    backend = _FakeRunBackend()
    service = _service(backend, packaged_exe)

    service.enable()
    service.enable()

    assert list(backend.values) == [VALUE_NAME]
    assert service.is_enabled() is True


def test_disable_removes_only_autohub_entry(packaged_exe) -> None:
    backend = _FakeRunBackend({VALUE_NAME: f'"{packaged_exe}"', "Other": "keep-me"})
    service = _service(backend, packaged_exe)

    service.disable()

    assert backend.values == {"Other": "keep-me"}
    assert service.is_enabled() is False


def test_disable_when_absent_is_a_no_op(packaged_exe) -> None:
    backend = _FakeRunBackend({"Other": "keep-me"})
    _service(backend, packaged_exe).disable()
    assert backend.values == {"Other": "keep-me"}


def test_is_enabled_is_false_when_entry_points_elsewhere(packaged_exe, tmp_path) -> None:
    backend = _FakeRunBackend({VALUE_NAME: f'"{tmp_path / "Old.exe"}"'})
    assert _service(backend, packaged_exe).is_enabled() is False


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("relative.exe", "full path"),
        ("AutoHub.bat", "executable"),
        ("python.exe", "Python interpreter"),
        ("pythonw.exe", "Python interpreter"),
        ("pytest.exe", "Python interpreter"),
    ],
)
def test_invalid_launch_targets_are_rejected(tmp_path, name, message) -> None:
    if name == "relative.exe":
        target = Path(name)
    else:
        target = tmp_path / name
        target.write_bytes(b"MZ")
    with pytest.raises(AutoStartError, match=message):
        validate_launch_target(target)


def test_missing_executable_is_rejected(tmp_path) -> None:
    with pytest.raises(AutoStartError, match="not found"):
        validate_launch_target(tmp_path / "Gone.exe")


def test_enable_with_invalid_target_writes_nothing(tmp_path) -> None:
    backend = _FakeRunBackend()
    with pytest.raises(AutoStartError):
        _service(backend, tmp_path / "python.exe").enable()
    assert backend.values == {}


def test_unsupported_service_refuses_writes_and_reports_disabled() -> None:
    service = AutoStartService.unsupported()
    assert service.is_supported is False
    assert service.is_enabled() is False
    with pytest.raises(AutoStartUnsupportedError):
        service.enable()
    with pytest.raises(AutoStartUnsupportedError):
        service.disable()


def test_developer_process_is_never_registered() -> None:
    # pytest runs from source, so the process is not frozen and no executable is available to register.
    assert packaged_executable() is None
    assert AutoStartService.for_current_process().is_supported is False


def test_packaged_executable_resolves_only_when_frozen(monkeypatch, packaged_exe) -> None:
    monkeypatch.setattr(autostart.sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart.sys, "executable", str(packaged_exe))
    assert packaged_executable() == packaged_exe.resolve()


def test_backend_errors_surface_as_user_facing_message(packaged_exe) -> None:
    backend = _FakeRunBackend()
    backend.failure = AutoStartError("The Windows startup setting could not be saved.")
    with pytest.raises(AutoStartError, match="could not be saved"):
        _service(backend, packaged_exe).enable()


class _FakeWinreg:
    """Minimal winreg surface that records which hive and access were requested."""

    HKEY_CURRENT_USER = "HKCU"
    HKEY_LOCAL_MACHINE = "HKLM"
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self) -> None:
        self.keys: dict[tuple[str, str], dict[str, str]] = {}
        self.opened: list[tuple[str, str, int]] = []

    class _Key:
        def __init__(self, data: dict[str, str]) -> None:
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *_exc) -> bool:
            return False

    def OpenKey(self, hive, path, _reserved, access):  # noqa: N802 - mirrors winreg
        self.opened.append((hive, path, access))
        if hive != self.HKEY_CURRENT_USER:
            raise AssertionError("Auto-start must use the per-user hive only")
        return self._Key(self.keys.setdefault((hive, path), {}))

    def QueryValueEx(self, key, name):  # noqa: N802
        if name not in key.data:
            raise FileNotFoundError(name)
        return key.data[name], self.REG_SZ

    def SetValueEx(self, key, name, _reserved, _kind, value):  # noqa: N802
        key.data[name] = value

    def DeleteValue(self, key, name):  # noqa: N802
        if name not in key.data:
            raise FileNotFoundError(name)
        del key.data[name]


def test_windows_backend_uses_current_user_run_key_only() -> None:
    winreg = _FakeWinreg()
    backend = WindowsRunKeyBackend(winreg)

    backend.write(VALUE_NAME, '"C:/AutoHub/AutoHub.exe"')
    assert backend.read(VALUE_NAME) == '"C:/AutoHub/AutoHub.exe"'
    backend.delete(VALUE_NAME)
    backend.delete(VALUE_NAME)  # absent value is not an error
    assert backend.read(VALUE_NAME) is None

    assert {hive for hive, _path, _access in winreg.opened} == {"HKCU"}
