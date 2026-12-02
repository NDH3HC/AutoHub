"""Pins the existing main window on top: SetWindowPos on Windows, the Qt window flag elsewhere."""

from __future__ import annotations

import ctypes
import functools
import logging
import sys
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

_log = logging.getLogger("autohub.shell")

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
_SWP_FLAGS = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
_GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008


class AlwaysOnTopError(RuntimeError):
    """The window order could not be changed; the window keeps its previous state."""


def is_windows() -> bool:
    return sys.platform == "win32"


def set_window_always_on_top(window: QWidget, enabled: bool) -> None:
    """Changes only the Z-order on Windows. Raises AlwaysOnTopError when the OS call fails."""
    if not is_windows():
        _set_qt_flag(window, enabled)
        return
    hwnd = int(window.winId())
    if hwnd == 0:
        raise AlwaysOnTopError("Window has no native handle.")
    native_zorder.set_topmost(hwnd, enabled)


def is_window_always_on_top(window: QWidget) -> bool:
    if not is_windows():
        return _has_qt_flag(window)
    return native_zorder.is_topmost(int(window.winId()))


def _has_qt_flag(window: QWidget) -> bool:
    from PySide6.QtCore import Qt

    return bool(window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)


class NativeZOrder(Protocol):
    def set_topmost(self, hwnd: int, enabled: bool) -> None: ...

    def is_topmost(self, hwnd: int) -> bool: ...


class _Win32ZOrder:
    def set_topmost(self, hwnd: int, enabled: bool) -> None:
        insert_after = HWND_TOPMOST if enabled else HWND_NOTOPMOST
        if not _user32().SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, _SWP_FLAGS):
            error = getattr(ctypes, "get_last_error", lambda: 0)()
            _log.warning("always_on_top.failed hwnd=%#x error=%d", hwnd, error)
            raise AlwaysOnTopError("Could not change the window order.")

    def is_topmost(self, hwnd: int) -> bool:
        return bool(int(_user32().GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)) & WS_EX_TOPMOST)


# Replaced in tests with a fake; production always uses the Win32 backend on Windows.
native_zorder: NativeZOrder = _Win32ZOrder()


@functools.cache
def _user32() -> ctypes.WinDLL:
    from ctypes import wintypes

    dll = ctypes.WinDLL("user32", use_last_error=True)
    dll.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    dll.SetWindowPos.restype = wintypes.BOOL
    dll.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    dll.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    return dll


def _set_qt_flag(window: QWidget, enabled: bool) -> None:
    from PySide6.QtCore import Qt

    stays_on_top = Qt.WindowType.WindowStaysOnTopHint
    if _has_qt_flag(window) == enabled:
        return
    was_visible = window.isVisible()
    was_maximized = window.isMaximized()
    geometry = window.normalGeometry() if was_maximized else window.geometry()
    flags = window.windowFlags() & ~stays_on_top
    if enabled:
        flags |= stays_on_top
    # Qt rebuilds the native handle here; this path is only used off Windows.
    window.setWindowFlags(flags)
    window.setGeometry(geometry)
    if was_visible:
        if was_maximized:
            window.showMaximized()
        else:
            window.show()
