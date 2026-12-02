"""Pin on Windows changes only the Z-order of the existing HWND; other platforms keep the Qt flag."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication, QPushButton

import app.shell.always_on_top as always_on_top
from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.shell.always_on_top import (
    HWND_NOTOPMOST,
    HWND_TOPMOST,
    SWP_NOACTIVATE,
    SWP_NOMOVE,
    SWP_NOSIZE,
    AlwaysOnTopError,
    is_window_always_on_top,
)

_STAYS_ON_TOP = Qt.WindowType.WindowStaysOnTopHint
_SWP_FLAGS = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


@pytest.fixture
def win_path(monkeypatch):
    """Forces the Windows code path; the autouse fake records native calls instead of moving windows."""
    monkeypatch.setattr(always_on_top, "is_windows", lambda: True)


@pytest.fixture
def window(qapp, win_path):
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    win = MainWindow(registry)
    win.resize(1000, 700)
    win.move(120, 90)
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


class _FakeUser32:
    """Records SetWindowPos arguments in place of the real user32 export."""

    def __init__(self, result: int = 1) -> None:
        self.result = result
        self.calls: list[tuple] = []

    def SetWindowPos(self, hwnd, insert_after, x, y, cx, cy, flags):  # noqa: N802 - mirrors the Win32 name
        self.calls.append((hwnd, insert_after, x, y, cx, cy, flags))
        return self.result


def _spy(win, name: str, calls: list[str], monkeypatch) -> None:
    original = getattr(win, name)

    def spy(*args, **kwargs):
        calls.append(name)
        return original(*args, **kwargs)

    monkeypatch.setattr(win, name, spy)


# --- Win32 backend ---------------------------------------------------------------------

def test_pin_on_calls_hwnd_topmost_with_no_move_size_or_activate(window, monkeypatch) -> None:
    fake = _FakeUser32()
    monkeypatch.setattr(always_on_top, "_user32", lambda: fake)
    monkeypatch.setattr(always_on_top, "native_zorder", always_on_top._Win32ZOrder())

    window.toggle_always_on_top()

    assert fake.calls == [(int(window.winId()), HWND_TOPMOST, 0, 0, 0, 0, _SWP_FLAGS)]
    assert _SWP_FLAGS & SWP_NOMOVE and _SWP_FLAGS & SWP_NOSIZE and _SWP_FLAGS & SWP_NOACTIVATE


def test_pin_off_calls_hwnd_notopmost(window, monkeypatch) -> None:
    fake = _FakeUser32()
    monkeypatch.setattr(always_on_top, "_user32", lambda: fake)
    monkeypatch.setattr(always_on_top, "native_zorder", always_on_top._Win32ZOrder())
    window.toggle_always_on_top()
    window.toggle_always_on_top()

    assert [call[1] for call in fake.calls] == [HWND_TOPMOST, HWND_NOTOPMOST]
    assert all(call[6] == _SWP_FLAGS for call in fake.calls)


def test_failed_set_window_pos_raises_typed_error(monkeypatch, window) -> None:
    fake = _FakeUser32(result=0)
    monkeypatch.setattr(always_on_top, "_user32", lambda: fake)
    monkeypatch.setattr(always_on_top, "native_zorder", always_on_top._Win32ZOrder())

    with pytest.raises(AlwaysOnTopError):
        always_on_top.set_window_always_on_top(window, True)


# --- window must not be recreated or re-shown -------------------------------------------

def test_pin_toggle_does_not_hide_show_or_resize_the_window(window, qapp, monkeypatch) -> None:
    calls: list[str] = []
    for name in (
        "hide",
        "show",
        "showNormal",
        "showMaximized",
        "setGeometry",
        "move",
        "resize",
        "activateWindow",
        "raise_",
        "setWindowFlags",
        "setWindowFlag",
    ):
        _spy(window, name, calls, monkeypatch)

    window.toggle_always_on_top()
    qapp.processEvents()
    window.toggle_always_on_top()
    qapp.processEvents()

    assert calls == []


def test_pin_toggle_never_mutates_qt_stays_on_top_flag(window, qapp) -> None:
    before = window.windowFlags()

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.windowFlags() == before
    assert not bool(window.windowFlags() & _STAYS_ON_TOP)

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.windowFlags() == before


def test_pin_toggle_keeps_the_same_native_handle(window, qapp) -> None:
    hwnd = int(window.winId())

    window.toggle_always_on_top()
    qapp.processEvents()
    assert int(window.winId()) == hwnd
    window.toggle_always_on_top()
    qapp.processEvents()
    assert int(window.winId()) == hwnd


def test_pin_toggle_keeps_maximized_state_and_normal_geometry(window, qapp) -> None:
    window.showMaximized()
    qapp.processEvents()
    normal = window.normalGeometry()

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.isMaximized()
    assert window.normalGeometry() == normal

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.isMaximized()
    assert window.normalGeometry() == normal


# --- logical state follows the native result --------------------------------------------

def test_logical_state_updates_only_after_native_success(window, qapp) -> None:
    received: list[bool] = []
    window.alwaysOnTopChanged.connect(received.append)

    window.toggle_always_on_top()
    qapp.processEvents()

    assert received == [True]
    assert window.always_on_top is True
    assert window.title_bar.pin_action().isChecked() is True


def test_failed_native_call_keeps_previous_state(window, qapp, monkeypatch) -> None:
    fake = always_on_top.native_zorder
    received: list[bool] = []
    window.alwaysOnTopChanged.connect(received.append)
    fake.fail_next = True

    window.toggle_always_on_top()
    qapp.processEvents()

    assert received == []
    assert window.always_on_top is False
    assert window.title_bar.pin_action().isChecked() is False
    assert window.title_bar._pin_button.isHidden()


def test_failed_native_call_while_pinned_keeps_pin_indicator_active(window, qapp) -> None:
    window.toggle_always_on_top()
    qapp.processEvents()
    always_on_top.native_zorder.fail_next = True

    window.toggle_always_on_top()
    qapp.processEvents()

    assert window.always_on_top is True
    assert window.title_bar.pin_action().isChecked() is True
    assert window.title_bar._pin_button.isVisibleTo(window.title_bar)


def test_invalid_native_handle_is_rejected_without_state_change(window, qapp, monkeypatch) -> None:
    monkeypatch.setattr(window, "winId", lambda: 0)

    window.toggle_always_on_top()
    qapp.processEvents()

    assert window.always_on_top is False
    assert window.title_bar.pin_action().isChecked() is False


def test_title_bar_indicator_uses_same_native_path(window, qapp, monkeypatch) -> None:
    calls: list[bool] = []
    real = always_on_top.native_zorder.set_topmost

    def spy(hwnd, enabled):
        calls.append(enabled)
        real(hwnd, enabled)

    monkeypatch.setattr(always_on_top.native_zorder, "set_topmost", spy)
    window.toggle_always_on_top()
    qapp.processEvents()
    button = window.title_bar.findChild(QPushButton, "pinButton")
    button.click()
    qapp.processEvents()

    assert calls == [True, False]
    assert window.always_on_top is False


def test_tray_restore_reasserts_pin_on_native_window(window, qapp, monkeypatch) -> None:
    window.toggle_always_on_top()
    qapp.processEvents()
    # Simulates the OS dropping TOPMOST while the window was hidden.
    always_on_top.native_zorder.topmost[int(window.winId())] = False
    window.hide()
    qapp.processEvents()

    window.restore_from_tray()
    qapp.processEvents()

    assert is_window_always_on_top(window) is True
    assert window.always_on_top is True
    assert window.title_bar.pin_action().isChecked() is True


# --- non-Windows fallback ---------------------------------------------------------------

def test_non_windows_fallback_uses_qt_stays_on_top_flag(qapp, monkeypatch) -> None:
    monkeypatch.setattr(always_on_top, "is_windows", lambda: False)
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    win = MainWindow(registry)
    win.show()
    qapp.processEvents()
    try:
        win.toggle_always_on_top()
        qapp.processEvents()
        assert bool(win.windowFlags() & _STAYS_ON_TOP)
        assert always_on_top.native_zorder.calls == []
        assert win.always_on_top is True
        assert is_window_always_on_top(win) is True

        win.toggle_always_on_top()
        qapp.processEvents()
        assert not bool(win.windowFlags() & _STAYS_ON_TOP)
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
