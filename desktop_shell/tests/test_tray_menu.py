"""Tray context menu: Open and Quit AutoHub, compact styling, routed to the existing restore and exit paths."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu

from app.core.content_open import ContentOpenMode, ContentOpenPolicy
from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.shell.tray import TrayController
from app.theme.qss import build_stylesheet
from app.theme.tokens import DARK_TOKENS, METRICS

_SEPARATOR = "---"
_MAX_COMPACT_WIDTH = 200


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


@pytest.fixture
def tray_available(monkeypatch):
    # Offscreen Qt reports no system tray, so the menu is exercised with availability forced on.
    monkeypatch.setattr(TrayController, "is_available", staticmethod(lambda: True))


@pytest.fixture
def tray(qapp, tray_available):
    controller = TrayController(QIcon())
    yield controller
    controller.deleteLater()
    qapp.processEvents()


class _Prefs:
    def __init__(self) -> None:
        self.keep_running = True
        self.mode = ContentOpenMode.MAIN_WINDOW


@pytest.fixture
def hidden_calls():
    return []


@pytest.fixture
def window(qapp, tray_available, hidden_calls):
    prefs = _Prefs()
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    win = MainWindow(
        registry,
        keep_running_on_close=lambda: prefs.keep_running,
        tray_icon=QIcon(),
        on_hidden_to_tray=lambda: hidden_calls.append("hidden"),
        content_open_policy=ContentOpenPolicy(lambda: prefs.mode),
    )
    win.show()
    qapp.processEvents()
    yield win
    win.deleteLater()
    qapp.processEvents()


def _labels(menu: QMenu) -> list[str]:
    return [_SEPARATOR if action.isSeparator() else action.text() for action in menu.actions()]


def _size_menu(menu: QMenu, qapp) -> None:
    # Production applies the shared stylesheet app-wide; mirror that here so row metrics match.
    menu.setStyleSheet(build_stylesheet(DARK_TOKENS, METRICS))
    menu.aboutToShow.emit()
    menu.ensurePolished()
    menu.adjustSize()
    qapp.processEvents()


# --- content and order ----------------------------------------------------------------

def test_menu_is_open_separator_quit_in_order(tray) -> None:
    assert _labels(tray.menu) == ["Open", _SEPARATOR, "Quit AutoHub"]


def test_menu_has_exactly_two_actions(tray) -> None:
    actions = [action for action in tray.menu.actions() if not action.isSeparator()]
    assert len(actions) == 2


def test_action_labels_are_exact(tray) -> None:
    assert tray.open_action.text() == "Open"
    assert tray.exit_action.text() == "Quit AutoHub"


def test_menu_has_no_legacy_or_extra_actions(tray) -> None:
    texts = [action.text() for action in tray.menu.actions()]
    assert "Open AutoHub" not in texts
    assert "Exit AutoHub" not in texts
    for extra in ("Settings", "Pin", "Account"):
        assert not any(extra in text for text in texts), extra


# --- routing --------------------------------------------------------------------------

def test_open_action_emits_only_the_restore_request(tray) -> None:
    restore: list[str] = []
    exit_: list[str] = []
    tray.restoreRequested.connect(lambda: restore.append("restore"))
    tray.exitRequested.connect(lambda: exit_.append("exit"))

    tray.open_action.trigger()

    assert restore == ["restore"]
    assert exit_ == []


def test_quit_action_emits_only_the_exit_request(tray) -> None:
    restore: list[str] = []
    exit_: list[str] = []
    tray.restoreRequested.connect(lambda: restore.append("restore"))
    tray.exitRequested.connect(lambda: exit_.append("exit"))

    tray.exit_action.trigger()

    assert exit_ == ["exit"]
    assert restore == []


def test_open_from_menu_restores_the_same_window(window, qapp) -> None:
    window.close()
    qapp.processEvents()
    assert not window.isVisible()

    window._tray.open_action.trigger()
    qapp.processEvents()

    assert window.isVisible()
    assert len(window.findChildren(TrayController)) == 1


def test_quit_from_menu_exits_without_hiding_to_tray(window, qapp, hidden_calls) -> None:
    window.close()
    qapp.processEvents()
    hidden_before = list(hidden_calls)

    window._tray.exit_action.trigger()
    qapp.processEvents()

    assert hidden_calls == hidden_before  # the explicit quit never re-enters hide-to-tray
    assert window._explicit_exit is True
    assert not window.isVisible()
    assert not window._tray.shown


def test_open_from_menu_keeps_pin_and_current_page(window, qapp) -> None:
    window.select_module("comparison")
    window.title_bar.pin_action().trigger()
    qapp.processEvents()
    module_key = window._current_module_key
    page = window.content_area.current_page()

    window.close()
    qapp.processEvents()
    window._tray.open_action.trigger()
    qapp.processEvents()

    assert window.always_on_top is True
    assert window.title_bar.pin_action().isChecked() is True
    assert window._current_module_key == module_key == "comparison"
    assert window.content_area.current_page() is page


# --- lifecycle ------------------------------------------------------------------------

def test_repeated_menu_use_keeps_one_menu_and_three_entries(tray) -> None:
    menu = tray.menu
    for _ in range(3):
        menu.aboutToShow.emit()

    assert tray.menu is menu
    assert _labels(menu) == ["Open", _SEPARATOR, "Quit AutoHub"]


def test_menu_uses_pointing_hand_cursor_without_global_override(tray) -> None:
    assert tray.menu.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert QApplication.overrideCursor() is None


# --- compact sizing and style ---------------------------------------------------------

def test_menu_width_is_compact_and_fits_the_labels(tray, qapp) -> None:
    menu = tray.menu
    _size_menu(menu, qapp)
    fm = menu.fontMetrics()
    longest = max(fm.horizontalAdvance(action.text()) for action in (tray.open_action, tray.exit_action))

    assert menu.minimumWidth() >= METRICS.tray_menu_min_width
    assert menu.width() >= longest + 2 * METRICS.tray_menu_item_padding_x
    assert menu.width() <= _MAX_COMPACT_WIDTH


def test_menu_width_grows_with_a_longer_label(tray, qapp) -> None:
    tray.exit_action.setText("Quit AutoHub and close every open background task now")
    _size_menu(tray.menu, qapp)

    assert tray.menu.minimumWidth() > METRICS.tray_menu_min_width


def test_action_rows_are_compact(tray, qapp) -> None:
    menu = tray.menu
    _size_menu(menu, qapp)
    min_row = menu.fontMetrics().height() + 2 * METRICS.tray_menu_item_padding_y

    for action in (tray.open_action, tray.exit_action):
        row = menu.actionGeometry(action).height()
        assert min_row <= row <= 44, action.text()


def test_tray_menu_style_is_in_the_shared_stylesheet() -> None:
    css = build_stylesheet(DARK_TOKENS, METRICS)
    assert "QMenu#trayMenu::item:selected" in css
    assert f"background: {DARK_TOKENS.hover_bg}" in css
    assert "QMenu#trayMenu::separator { height: 1px" in css
    assert "QMenu#trayMenu::item" in css
