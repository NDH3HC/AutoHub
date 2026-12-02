"""External Settings entry always lands on General; internal Settings navigation and Back are unchanged."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QPushButton

import app.settings.module as settings_module
from app.core.content_open import ContentOpenMode
from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.settings.module import build_settings_module
from app.settings.pages import SettingsPage
from app.settings.privacy.privacy_page import PrivacyPage
from app.settings.store import SettingsStore
from app.shell.more_menu import MoreMenu
from app.testing.module import build_test_module


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


class _Backend:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def write(self, target: str, secret: str) -> None:
        self.data[target] = secret

    def read(self, target: str) -> str | None:
        return self.data.get(target)

    def delete(self, target: str) -> None:
        self.data.pop(target, None)


class _Order:
    def __init__(self) -> None:
        self.ids: list[str] = []

    def load_ids(self) -> list[str]:
        return list(self.ids)

    def save_ids(self, ids) -> None:  # noqa: ANN001
        self.ids = list(ids)


def _memory_store() -> ExcelPasswordCredentialStore:
    return ExcelPasswordCredentialStore(_Backend(), _Order())


@pytest.fixture
def store(tmp_path) -> SettingsStore:
    return SettingsStore(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))


@pytest.fixture
def memory_privacy(monkeypatch):
    excel = _memory_store()
    powerpoint = _memory_store()
    monkeypatch.setattr(
        settings_module,
        "_build_privacy",
        lambda parent: PrivacyPage(excel, parent, powerpoint_store=powerpoint),
    )
    return excel, powerpoint


@pytest.fixture
def window(qapp, store, memory_privacy):
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    windows: list[MainWindow] = []
    registry.register(build_test_module(lambda key, nav: windows[0].show_navigation(key, nav)))
    registry.register(build_settings_module(store, lambda _show: None, lambda _collapse: None))
    win = MainWindow(registry)
    windows.append(win)
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    win.deleteLater()
    qapp.processEvents()


@pytest.fixture
def no_dialog_exec(monkeypatch):
    calls: list[str] = []

    def fail(name: str):
        def guard(*_args, **_kwargs):
            calls.append(name)
            raise AssertionError(f"{name} must not be used by Settings navigation")

        return guard

    monkeypatch.setattr(QMenu, "exec", fail("QMenu.exec"))
    monkeypatch.setattr(QDialog, "exec", fail("QDialog.exec"))
    return calls


def _settings(win: MainWindow) -> SettingsPage:
    page = win.content_area.current_page()
    assert isinstance(page, SettingsPage)
    return page


def _selected_sidebar_key(page: SettingsPage) -> str:
    selected = [key for key, item in page.sidebar._items.items() if item.property("selected") == "true"]
    assert len(selected) == 1, selected
    return selected[0]


def _leave_settings(win: MainWindow, qapp) -> None:
    win.select_module("test")
    qapp.processEvents()
    assert win._current_module_key == "test"


def _reopen_via_more(win: MainWindow, qapp) -> None:
    win.title_bar.findChild(QPushButton, "moreButton").click()
    qapp.processEvents()
    menu = win.title_bar.findChild(MoreMenu)
    assert menu is not None
    menu.settings_action().trigger()
    qapp.processEvents()


def _press_ctrl_comma(win: MainWindow, qapp) -> None:
    win.activateWindow()
    qapp.processEvents()
    QTest.keySequence(win, QKeySequence("Ctrl+,"))
    qapp.processEvents()


# --- external entry lands on General ---------------------------------------------------

def test_more_settings_opens_general(window, qapp, no_dialog_exec) -> None:
    _reopen_via_more(window, qapp)
    page = _settings(window)
    assert _selected_sidebar_key(page) == "general"
    assert page._current == "general"
    assert page._stack.currentWidget() is page._pages["general"]
    assert no_dialog_exec == []


def test_ctrl_comma_opens_general(window, qapp) -> None:
    _leave_settings(window, qapp)
    _press_ctrl_comma(window, qapp)
    page = _settings(window)
    assert _selected_sidebar_key(page) == "general"
    assert page._stack.currentWidget() is page._pages["general"]


def test_open_settings_method_opens_general(window, qapp) -> None:
    _leave_settings(window, qapp)
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    assert _selected_sidebar_key(page) == "general"


@pytest.mark.parametrize("previous", ["appearance", "privacy"])
def test_reopen_after_previous_section_lands_on_general(window, qapp, previous) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    assert page.show_section(previous)
    qapp.processEvents()

    _leave_settings(window, qapp)
    window.open_settings()
    qapp.processEvents()

    page = _settings(window)
    assert _selected_sidebar_key(page) == "general"
    assert page._stack.currentWidget() is page._pages["general"]


@pytest.mark.parametrize("child", ["excel", "powerpoint"])
def test_reopen_after_password_child_lands_on_general(window, qapp, child) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    page.open_target("privacy", child)
    qapp.processEvents()
    privacy = page._pages["privacy"]._page
    assert privacy._manager is not None  # the child editor is open before leaving

    _leave_settings(window, qapp)
    window.open_settings()
    qapp.processEvents()

    page = _settings(window)
    assert _selected_sidebar_key(page) == "general"
    assert page._stack.currentWidget() is page._pages["general"]
    assert privacy._manager is None  # a clean child editor was dropped on leave


def test_dirty_password_child_keeps_its_guard_and_is_not_discarded(window, qapp) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    page.open_target("privacy", "excel")
    qapp.processEvents()
    privacy = page._pages["privacy"]._page
    manager = privacy._manager
    assert manager is not None
    manager._add_row()
    manager._rows[-1].edit.setText("pending-value")
    qapp.processEvents()

    window.select_module("test")  # leaving Settings does not bypass the dirty child guard
    qapp.processEvents()
    window.open_settings()
    qapp.processEvents()

    page = _settings(window)
    assert page._current == "privacy"
    assert privacy._manager is manager  # the dirty editor and its pending value survive
    assert manager._rows[-1].edit.text() == "pending-value"


# --- internal Settings navigation is not forced back to General -------------------------

def test_user_selected_privacy_stays_on_privacy(window, qapp) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    page.sidebar.select("privacy")
    qapp.processEvents()
    assert page._current == "privacy"
    assert _selected_sidebar_key(page) == "privacy"


def test_internal_navigation_general_appearance_privacy_all_work(window, qapp) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    for key in ("appearance", "privacy", "general"):
        assert page.show_section(key)
        qapp.processEvents()
        assert page._current == key
        assert page._stack.currentWidget() is page._pages[key]


def test_appearance_remains_usable_after_settings_opens(window, qapp) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    assert page.show_section("appearance")
    qapp.processEvents()
    assert page._current == "appearance"
    assert page._stack.currentWidget() is page._pages["appearance"]


def test_privacy_remains_usable_after_settings_opens(window, qapp) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    page.open_target("privacy", "excel")
    qapp.processEvents()
    privacy = page._pages["privacy"]._page
    assert privacy._manager is not None
    assert privacy._stack.currentWidget() is privacy._child_host


# --- explicit search navigation ---------------------------------------------------------

def test_explicit_search_result_opens_privacy_child(window, qapp) -> None:
    window.open_settings()
    qapp.processEvents()
    page = _settings(window)
    page.sidebar._search.setText("PowerPoint")
    qapp.processEvents()
    results = [b for b in page.sidebar.findChildren(QPushButton) if b.objectName() == "settingsSearchResult"]
    assert results, "expected a PowerPoint search result"
    results[0].click()
    qapp.processEvents()

    assert page._current == "privacy"
    privacy = page._pages["privacy"]._page
    assert privacy._manager is not None
    assert privacy._manager_card is privacy._powerpoint_card


# --- shared route, Back, reuse, state, and More/Pin ------------------------------------

def test_more_menu_routes_through_shared_open_settings(window, qapp, monkeypatch) -> None:
    calls: list[str] = []
    real_open = window.open_settings

    def spy() -> None:
        calls.append("open_settings")
        real_open()

    monkeypatch.setattr(window, "open_settings", spy)
    _reopen_via_more(window, qapp)
    assert calls == ["open_settings"]


def test_ctrl_comma_routes_through_shared_open_settings(window, qapp, monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(window, "open_settings", lambda: calls.append("open_settings"))
    window.title_bar.settings_action().trigger()
    assert calls == ["open_settings"]


def test_back_restores_previous_main_page_after_external_settings(window, qapp) -> None:
    window.select_module("test")
    qapp.processEvents()
    test_page = window.content_area.current_page()

    window.open_settings()
    qapp.processEvents()
    assert _selected_sidebar_key(_settings(window)) == "general"

    window.go_back()
    qapp.processEvents()
    assert window._current_module_key == "test"
    assert window.content_area.current_page() is test_page


def test_settings_page_instance_is_reused_not_recreated(window, qapp) -> None:
    window.open_settings()
    qapp.processEvents()
    first = window.content_area.current_page()

    _leave_settings(window, qapp)
    window.open_settings()
    qapp.processEvents()

    assert window.content_area.current_page() is first


def test_general_preferences_are_not_reset_by_default_entry(window, qapp, store) -> None:
    store.auto_start = False
    store.keep_running_on_close = True
    store.content_open_mode = ContentOpenMode.NEW_WINDOW

    window.open_settings()
    qapp.processEvents()
    _leave_settings(window, qapp)
    window.open_settings()
    qapp.processEvents()

    assert store.keep_running_on_close is True
    assert store.content_open_mode is ContentOpenMode.NEW_WINDOW
    assert store.auto_start is False


def test_pin_and_more_menu_behavior_unchanged(window, qapp) -> None:
    pin = window.title_bar.pin_action()
    assert pin.text() == "Pin window on top"
    assert pin.isChecked() is False
    pin.trigger()
    qapp.processEvents()
    assert window.always_on_top is True

    window.open_settings()
    qapp.processEvents()
    assert window.always_on_top is True  # opening Settings does not change the pin
    assert _selected_sidebar_key(_settings(window)) == "general"
    pin.trigger()
    qapp.processEvents()
    assert window.always_on_top is False
