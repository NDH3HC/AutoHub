"""Packaged resource lookup and Windows application identity. Independent of the UI layer."""

from __future__ import annotations

import sys
from pathlib import Path

APP_USER_MODEL_ID = "AutoHub.Desktop.Application"


def resource_dir() -> Path:
    """Folder that holds packaged resources; PyInstaller extracts to _MEIPASS."""
    base = getattr(sys, "_MEIPASS", None)
    if base is not None:
        return Path(base) / "app" / "resources"
    return Path(__file__).resolve().parent.parent / "resources"


def resource_path(name: str) -> Path:
    return resource_dir() / name


def packaged_executable() -> Path | None:
    """The running frozen executable, or None when running from source so no interpreter is ever registered."""
    if not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve()


def set_windows_app_user_model_id(model_id: str = APP_USER_MODEL_ID) -> None:
    """Gives the Windows taskbar a stable identity separate from python.exe; no-op elsewhere."""
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(model_id)
