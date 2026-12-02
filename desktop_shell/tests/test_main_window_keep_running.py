"""MainWindow close policy: keep-running hides to tray, tray restores the same window, explicit exit really quits."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.core.content_open import ContentOpenMode, ContentOpenPolicy
from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.shell.tray import TrayController


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


class _Prefs:
    """Stands in for SettingsStore for the window; real persistence is covered by the store tests."""

    def __init__(self) -> None:
        self.keep_running = False
        self.mode = ContentOpenMode.MAIN_WINDOW


@pytest.fixture
def tray_available(monkeypatch):
    # Offscreen Qt reports no system tray, so the lifecycle is exercised with availability forced on.
    monkeypatch.setattr(TrayController, "is_available", staticmethod(lambda: True))


@pytest.fixture
def hidden_calls():
    return []


@pytest.fixture
def prefs():
    return _Prefs()


@pytest.fixture
def make_window(qapp, prefs, hidden_calls):
    created: list[MainWindow] = []

    def _make(*, with_tray: bool = True) -> MainWindow:
        registry = ModuleRegistry()
        for module in create_demo_modules():
            registry.register(module)
        win = MainWindow(
            registry,
            keep_running_on_close=lambda: prefs.keep_running,
            tray_icon=QIcon() if with_tray else None,
            on_hidden_to_tray=lambda: hidden_calls.append("hidden"),
            content_open_policy=ContentOpenPolicy(lambda: prefs.mode),
        )
        win.show()
        qapp.processEvents()
        created.append(win)
        return win

    yield _make
    for win in created:
        win.deleteLater()
    qapp.processEvents()


def _tray(win: MainWindow) -> TrayController:
    assert win._tray is not None
    return win._tray


def _trays(win: MainWindow) -> list[TrayController]:
    return win.findChildren(TrayController)


# --- close policy ----------------------------------------------------------------------

def test_keep_running_off_close_takes_the_normal_path(make_window, prefs, hidden_calls, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = False
    win.close()
    qapp.processEvents()

    assert hidden_calls == []
    assert not _tray(win).shown
    assert not win.isVisible()


def test_keep_running_on_close_hides_window_and_keeps_tray(make_window, prefs, hidden_calls, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.refresh_tray()
    qapp.processEvents()

    assert win.close() is False  # the close event is ignored so the window stays alive
    qapp.processEvents()

    assert not win.isVisible()
    assert _tray(win).shown
    assert hidden_calls == ["hidden"]


def test_keep_running_on_falls_back_to_normal_close_without_a_tray(make_window, prefs, hidden_calls, tray_available, qapp, monkeypatch) -> None:
    monkeypatch.setattr(TrayController, "is_available", staticmethod(lambda: False))
    win = make_window()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()

    # Without a usable tray the window would have no way back, so the close must not hide it.
    assert hidden_calls == []
    assert not win.isVisible()


def test_disabling_keep_running_makes_next_close_normal(make_window, prefs, hidden_calls, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()

    prefs.keep_running = False
    win.refresh_tray()
    win.close()
    qapp.processEvents()

    assert hidden_calls == ["hidden"]  # only the first close was hidden
    assert not win.isVisible()
    assert not _tray(win).shown


# --- restore --------------------------------------------------------------------------

def test_tray_restore_shows_the_same_window(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()

    assert win.isVisible()


def test_restore_preserves_module_navigation_and_page(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    win.select_module("comparison")
    qapp.processEvents()
    page = win.content_area.current_page()
    module_key = win._current_module_key

    prefs.keep_running = True
    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()

    assert win._current_module_key == module_key == "comparison"
    assert win.content_area.current_page() is page


def test_restore_does_not_navigate_to_a_default_page(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    win.select_module("webflow")
    qapp.processEvents()
    history_before = (win._history.can_go_back, win._history.can_go_forward)

    prefs.keep_running = True
    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()

    assert win._current_module_key == "webflow"
    assert (win._history.can_go_back, win._history.can_go_forward) == history_before


def test_restore_from_minimized_clears_minimized_state(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.showMinimized()
    qapp.processEvents()
    win.close()
    qapp.processEvents()

    win.restore_from_tray()
    qapp.processEvents()

    assert not (win.windowState() & Qt.WindowState.WindowMinimized)
    assert win.isVisible()


def test_tray_open_action_restores_the_window(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()

    _tray(win).open_action.trigger()
    qapp.processEvents()

    assert win.isVisible()


def test_tray_click_restores_the_window(make_window, prefs, tray_available, qapp) -> None:
    from PySide6.QtWidgets import QSystemTrayIcon

    win = make_window()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()

    _tray(win)._on_activated(QSystemTrayIcon.ActivationReason.Trigger)
    qapp.processEvents()

    assert win.isVisible()


# --- explicit exit --------------------------------------------------------------------

def test_tray_exit_terminates_without_hiding_to_tray(make_window, prefs, hidden_calls, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()
    hidden_calls.clear()

    _tray(win).exit_action.trigger()
    qapp.processEvents()

    assert hidden_calls == []  # the explicit exit must not re-enter the hide-to-tray path
    assert win._explicit_exit is True
    assert not win.isVisible()
    assert not _tray(win).shown


def test_explicit_exit_bypasses_keep_running_on_close(make_window, prefs, hidden_calls, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.refresh_tray()
    win.request_exit()
    qapp.processEvents()

    assert hidden_calls == []
    assert not win.isVisible()


def test_menu_exit_path_is_still_normal_close_without_keep_running(make_window, prefs, hidden_calls, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = False
    win.title_bar.closeRequested.emit()
    qapp.processEvents()

    assert hidden_calls == []
    assert not win.isVisible()


# --- single tray icon and repeated cycles ----------------------------------------------

def test_repeated_close_and_restore_keeps_one_tray_and_one_window(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    page = None
    for cycle in range(5):
        if page is None:
            page = win.content_area.current_page()
        win.close()
        qapp.processEvents()
        win.restore_from_tray()
        qapp.processEvents()
        assert win.isVisible(), f"cycle {cycle}"
        assert win.content_area.current_page() is page

    assert len(_trays(win)) == 1
    assert len([w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow) and w is win]) == 1


def test_refresh_tray_never_creates_a_second_icon(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    for _ in range(3):
        win.refresh_tray()
    assert len(_trays(win)) == 1


# --- pin interaction -------------------------------------------------------------------

_STAYS_ON_TOP = Qt.WindowType.WindowStaysOnTopHint


def test_pinned_window_stays_pinned_across_tray_round_trip(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    win.title_bar.pin_action().trigger()
    qapp.processEvents()
    prefs.keep_running = True

    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()

    assert win.always_on_top is True
    assert bool(win.windowFlags() & _STAYS_ON_TOP)
    assert win.title_bar.pin_action().isChecked() is True


def test_unpinned_window_stays_unpinned_across_tray_round_trip(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()

    assert win.always_on_top is False
    assert not bool(win.windowFlags() & _STAYS_ON_TOP)
    assert win.title_bar.pin_action().isChecked() is False


def test_pin_indicator_stays_synchronized_after_restore(make_window, prefs, tray_available, qapp) -> None:
    win = make_window()
    win.title_bar.pin_action().trigger()
    qapp.processEvents()
    prefs.keep_running = True
    win.close()
    qapp.processEvents()
    win.restore_from_tray()
    qapp.processEvents()

    assert win.title_bar._pin_button.isVisibleTo(win.title_bar)
    win.title_bar.unpinRequested.emit()
    qapp.processEvents()
    assert win.always_on_top is False
    assert not win.title_bar._pin_button.isVisibleTo(win.title_bar)


# --- content-open policy wiring --------------------------------------------------------

def test_content_open_policy_defaults_to_main_window(make_window, qapp) -> None:
    win = make_window()
    assert win.content_open_policy.get_content_open_mode() is ContentOpenMode.MAIN_WINDOW
    assert win.content_open_policy.resolve(supports_new_window=True) is ContentOpenMode.MAIN_WINDOW


def test_content_open_policy_reflects_preference_without_routing_new_windows(make_window, prefs, qapp) -> None:
    win = make_window()
    prefs.mode = ContentOpenMode.NEW_WINDOW
    # No flow declares detached support yet, so NEW_WINDOW never changes routing.
    assert win.content_open_policy.get_content_open_mode() is ContentOpenMode.NEW_WINDOW
    assert win.content_open_policy.resolve(supports_new_window=False) is ContentOpenMode.MAIN_WINDOW
