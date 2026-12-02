"""Per-user sign-in startup for the packaged AutoHub app. The Run value is the source of truth."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Protocol

from app.core.resources import packaged_executable

VALUE_NAME = "AutoHub"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
UNSUPPORTED_MESSAGE = "Auto-start is available only in the installed AutoHub app."
_INTERPRETER_NAMES = frozenset({"python", "pythonw", "py", "pyw", "pytest"})


class AutoStartError(Exception):
    """Carries a user-facing message; never includes registry paths."""


class AutoStartUnsupportedError(AutoStartError):
    """This process is not a packaged Windows build, so no startup entry may be written."""


class RunValueBackend(Protocol):
    def read(self, name: str) -> str | None: ...

    def write(self, name: str, command: str) -> None: ...

    def delete(self, name: str) -> None: ...


class WindowsRunKeyBackend:
    """Reads and writes one named value under the per-user Run key. No HKLM access, no elevation."""

    def __init__(self, winreg_module: Any | None = None) -> None:
        self._winreg = winreg_module if winreg_module is not None else _load_winreg()

    def read(self, name: str) -> str | None:
        winreg = self._winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
                value, _kind = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise AutoStartError("The Windows startup setting could not be read.") from error
        return str(value)

    def write(self, name: str, command: str) -> None:
        winreg = self._winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        except OSError as error:
            raise AutoStartError("The Windows startup setting could not be saved.") from error

    def delete(self, name: str) -> None:
        winreg = self._winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            return
        except OSError as error:
            raise AutoStartError("The Windows startup setting could not be removed.") from error


class AutoStartService:
    """Adds or removes only AutoHub's own Run value. Other startup entries are never read back or changed."""

    def __init__(self, backend: RunValueBackend | None, executable: Path | None) -> None:
        self._backend = backend
        self._executable = executable

    @classmethod
    def for_current_process(cls) -> AutoStartService:
        executable = packaged_executable()
        if sys.platform != "win32" or executable is None:
            return cls.unsupported()
        return cls(WindowsRunKeyBackend(), executable)

    @classmethod
    def unsupported(cls) -> AutoStartService:
        return cls(None, None)

    @property
    def is_supported(self) -> bool:
        return self._backend is not None and self._executable is not None

    def is_enabled(self) -> bool:
        """True only when the entry launches the current packaged executable, so the checkbox never lies."""
        if self._backend is None or self._executable is None:
            return False
        return self._backend.read(VALUE_NAME) == _quoted(self._executable)

    def enable(self) -> None:
        backend, executable = self._require_supported()
        backend.write(VALUE_NAME, _quoted(validate_launch_target(executable)))

    def disable(self) -> None:
        backend, _executable = self._require_supported()
        backend.delete(VALUE_NAME)

    def _require_supported(self) -> tuple[RunValueBackend, Path]:
        if self._backend is None or self._executable is None:
            raise AutoStartUnsupportedError(UNSUPPORTED_MESSAGE)
        return self._backend, self._executable


def validate_launch_target(path: Path) -> Path:
    """Rejects anything that would register a developer interpreter or a missing file."""
    if not path.is_absolute():
        raise AutoStartError("Auto-start needs the full path to the AutoHub executable.")
    if path.suffix.lower() != ".exe":
        raise AutoStartError("Auto-start needs the AutoHub executable.")
    if path.stem.lower() in _INTERPRETER_NAMES:
        raise AutoStartError("Auto-start cannot use a Python interpreter.")
    if not path.is_file():
        raise AutoStartError("The AutoHub executable was not found.")
    return path


def _quoted(path: Path) -> str:
    return f'"{path}"'


def _load_winreg() -> Any:
    import winreg  # Windows-only; imported lazily so this module loads on other platforms.

    return winreg
