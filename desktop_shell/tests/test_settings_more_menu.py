"""Settings entry through the top-bar More menu: no AppBar item, one anchored menu, routing, Back restore, shortcut."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSettings, QSize, Qt
from PySide6.QtGui import QCursor, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QPushButton

import app.settings.module as settings_module
from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.settings.module import build_settings_module
from app.settings.pages import SettingsPage
from app.settings.privacy.privacy_page import PrivacyPage
from app.settings.store import SettingsStore
from app.shell.always_on_top import is_window_always_on_top
from app.shell.more_menu import MoreMenu, anchored_menu_position
from app.testing.module import build_test_module
from app.theme.qss import build_stylesheet
from app.theme.tokens import DARK_TOKENS, METRICS


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


class _MemoryBackend:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def write(self, target: str, secret: str) -> None:
        self.data[target] = secret

    def read(self, target: str) -> str | None:
        return self.data.get(target)

    def delete(self, target: str) -> None:
        self.data.pop(target, None)


class _MemoryOrder:
    def __init__(self) -> None:
        self.ids: list[str] = []

    def load_ids(self) -> list[str]:
        return list(self.ids)

    def save_ids(self, ids) -> None:  # noqa: ANN001
        self.ids = list(ids)


def _memory_store() -> ExcelPasswordCredentialStore:
    return ExcelPasswordCredentialStore(_MemoryBackend(), _MemoryOrder())


@pytest.fixture
def no_dialog_exec(monkeypatch):
    """Fails any modal call made while the More menu or Settings is used."""
    calls: list[str] = []

    def fail(name: str):
        def guard(*_args, **_kwargs):
            calls.append(name)
            raise AssertionError(f"{name} must not be used by the Settings entry")

        return guard

    monkeypatch.setattr(QMenu, "exec", fail("QMenu.exec"))
    monkeypatch.setattr(QDialog, "exec", fail("QDialog.exec"))
    return calls


@pytest.fixture
def memory_privacy(monkeypatch):
    """Keeps the lazily built Privacy page off real Windows credentials."""
    excel = _memory_store()
    powerpoint = _memory_store()
    monkeypatch.setattr(
        settings_module,
        "_build_privacy",
        lambda parent: PrivacyPage(excel, parent, powerpoint_store=powerpoint),
    )
    return excel, powerpoint


@pytest.fixture
def window(qapp, tmp_path):
    store = SettingsStore(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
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


def _more_button(win: MainWindow) -> QPushButton:
    button = win.title_bar.findChild(QPushButton, "moreButton")
    assert button is not None
    return button


def _menus(win: MainWindow) -> list[MoreMenu]:
    return win.title_bar.findChildren(MoreMenu)


def _open_more(win: MainWindow, qapp) -> MoreMenu:
    _more_button(win).click()
    qapp.processEvents()
    menus = _menus(win)
    assert len(menus) == 1
    assert menus[0].isVisible()
    return menus[0]


def _press_escape(menu: QMenu) -> None:
    QApplication.sendEvent(menu, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))


# --- AppBar and button ---------------------------------------------------------------

def test_settings_is_not_an_app_bar_item(window) -> None:
    assert "settings" not in window.app_bar.module_keys()
    assert list(window.app_bar.module_keys()) == ["home", "comparison", "webflow", "test"]
    assert window._registry.get("settings").label == "Settings"


def test_more_button_has_accessible_name_and_tooltip(window) -> None:
    button = _more_button(window)
    assert button.toolTip() == "More options"
    assert button.accessibleName() == "More options"


# --- cursors -------------------------------------------------------------------------

def test_more_button_uses_pointing_hand_cursor(window) -> None:
    assert _more_button(window).cursor().shape() == Qt.CursorShape.PointingHandCursor


def test_visible_pin_indicator_uses_pointing_hand_cursor(window, qapp) -> None:
    window.toggle_always_on_top()
    qapp.processEvents()
    indicator = _pin_indicator(window)
    assert indicator.isVisible()
    assert indicator.cursor().shape() == Qt.CursorShape.PointingHandCursor


def test_hidden_pin_indicator_is_not_interactive(window, qapp) -> None:
    indicator = _pin_indicator(window)
    assert indicator.isHidden()
    assert not indicator.isVisibleTo(window.title_bar)


def test_more_menu_uses_pointing_hand_cursor_for_its_actions(window, qapp) -> None:
    menu = _open_more(window, qapp)
    assert menu.cursor().shape() == Qt.CursorShape.PointingHandCursor
    _press_escape(menu)
    qapp.processEvents()


def test_title_bar_drag_area_keeps_default_cursor(window) -> None:
    assert window.title_bar.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_pin_and_settings_actions_remain_functional_with_cursor(window, qapp, no_dialog_exec) -> None:
    menu = _open_more(window, qapp)
    menu.pin_action().trigger()
    qapp.processEvents()
    assert window.always_on_top is True
    assert window.title_bar.pin_action().isChecked() is True

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.always_on_top is False

    menu = _open_more(window, qapp)
    menu.settings_action().trigger()
    qapp.processEvents()
    assert window._current_module_key == "settings"
    assert no_dialog_exec == []


# --- menu behavior -------------------------------------------------------------------

def test_more_click_opens_one_menu_with_pin_then_settings(window, qapp) -> None:
    menu = _open_more(window, qapp)
    actions = [a for a in menu.actions() if not a.isSeparator()]
    assert [a.text() for a in actions] == ["Pin window on top", "Settings"]
    assert not actions[1].icon().isNull()
    _press_escape(menu)


_MENU_SIZE = QSize(449, 84)
_SCREEN = QRect(0, 0, 1920, 1080)


def _fit_window(win, qapp) -> None:
    """Keeps the window and its More button inside the offscreen screen."""
    available = win.screen().availableGeometry()
    win.resize(760, 500)
    win.move(available.left() + 20, available.top() + 20)
    qapp.processEvents()


def _more_rect(win) -> QRect:
    button = _more_button(win)
    return QRect(button.mapToGlobal(QPoint(0, 0)), QSize(button.width(), button.height()))


def _move_more_button_to(win, qapp, left: int, top: int) -> None:
    offset = _more_button(win).mapToGlobal(QPoint(0, 0)) - win.pos()
    win.move(QPoint(left, top) - offset)
    qapp.processEvents()


def _center_more_button(win, qapp) -> None:
    """Places the More button mid-screen so a centred menu fits without clamping."""
    available = win.screen().availableGeometry()
    _move_more_button_to(win, qapp, available.left() + 300, available.top() + 40)


def test_menu_is_anchored_below_more_button(window, qapp) -> None:
    _fit_window(window, qapp)
    menu = _open_more(window, qapp)
    button = _more_rect(window)
    gap = menu.pos().y() - (button.bottom() + 1)
    assert 2 <= gap <= 6
    _press_escape(menu)


def _assert_centered_under(menu, button: QRect, tolerance: int = 2) -> None:
    menu_center = menu.x() + menu.width() / 2
    button_center = button.left() + button.width() / 2
    assert abs(menu_center - button_center) <= tolerance


def test_menu_is_centered_under_more_button(window, qapp) -> None:
    _center_more_button(window, qapp)
    menu = _open_more(window, qapp)
    _assert_centered_under(menu, _more_rect(window))
    _press_escape(menu)


def test_menu_position_ignores_the_mouse_cursor(window, qapp, monkeypatch) -> None:
    _center_more_button(window, qapp)
    monkeypatch.setattr(QCursor, "pos", staticmethod(lambda *_args: QPoint(0, 0)))
    menu = _open_more(window, qapp)
    _assert_centered_under(menu, _more_rect(window))
    _press_escape(menu)


def test_menu_anchor_is_the_same_when_pinned(window, qapp) -> None:
    window.toggle_always_on_top()
    _center_more_button(window, qapp)
    qapp.processEvents()
    menu = _open_more(window, qapp)
    button = _more_rect(window)
    _assert_centered_under(menu, button)
    assert 2 <= menu.y() - (button.bottom() + 1) <= 6
    _press_escape(menu)
    qapp.processEvents()
    window.toggle_always_on_top()


def test_menu_is_positioned_once_before_popup(window, qapp, monkeypatch) -> None:
    _fit_window(window, qapp)
    menu = window.title_bar.findChild(MoreMenu)
    calls: list[tuple[str, object]] = []
    real_popup = menu.popup
    monkeypatch.setattr(menu, "popup", lambda pos, *a, **k: (calls.append(("popup", QPoint(pos))), real_popup(pos, *a, **k)))
    monkeypatch.setattr(menu, "move", lambda *a, **k: calls.append(("move", a)))
    _more_button(window).click()
    qapp.processEvents()
    assert [name for name, _ in calls] == ["popup"]
    assert menu.pos() == calls[0][1]
    _press_escape(menu)


def test_menu_stays_on_screen_when_more_button_is_near_right_edge(window, qapp) -> None:
    _fit_window(window, qapp)
    available = window.screen().availableGeometry()
    _move_more_button_to(window, qapp, available.right() - 40, available.top() + 40)
    menu = _open_more(window, qapp)
    assert menu.x() >= available.left()
    assert menu.x() + menu.width() <= available.right() + 1
    _press_escape(menu)


def test_menu_stays_on_screen_when_more_button_is_near_left_edge(window, qapp) -> None:
    _fit_window(window, qapp)
    available = window.screen().availableGeometry()
    _move_more_button_to(window, qapp, available.left() + 4, available.top() + 40)
    menu = _open_more(window, qapp)
    assert available.left() <= menu.x() <= available.left() + 4
    _press_escape(menu)


def test_menu_flips_above_more_button_when_there_is_no_room_below(window, qapp) -> None:
    _fit_window(window, qapp)
    available = window.screen().availableGeometry()
    _move_more_button_to(window, qapp, available.left() + 300, available.bottom() - 60)
    menu = _open_more(window, qapp)
    button = _more_rect(window)
    assert menu.y() + menu.height() <= button.top()
    assert menu.y() >= available.top()
    _assert_centered_under(menu, button)
    _press_escape(menu)


def test_anchored_position_centers_under_button_and_leaves_a_gap() -> None:
    button = QRect(1500, 20, 32, 32)
    pos = anchored_menu_position(button, _MENU_SIZE, _SCREEN, 4)
    assert abs((pos.x() + _MENU_SIZE.width() / 2) - (button.left() + button.width() / 2)) <= 2
    assert pos.y() == button.bottom() + 1 + 4


def test_anchored_position_centers_menus_of_any_width() -> None:
    button = QRect(1500, 20, 32, 32)
    for width in (260, 300, 449):
        pos = anchored_menu_position(button, QSize(width, 84), _SCREEN, 4)
        assert abs((pos.x() + width / 2) - (button.left() + button.width() / 2)) <= 2


def test_anchored_position_clamps_to_left_and_right_screen_edges() -> None:
    left = anchored_menu_position(QRect(100, 20, 32, 32), _MENU_SIZE, _SCREEN, 4)
    assert left.x() == 0
    right = anchored_menu_position(QRect(1900, 20, 32, 32), _MENU_SIZE, _SCREEN, 4)
    assert right.x() + 449 == _SCREEN.right() + 1


def test_anchored_position_flips_above_when_there_is_no_room_below() -> None:
    button = QRect(1500, 1000, 32, 32)
    pos = anchored_menu_position(button, _MENU_SIZE, _SCREEN, 4)
    assert pos.y() == 1000 - 4 - 84
    assert pos.y() + 84 <= button.top()


def test_repeated_more_clicks_never_duplicate_menus(window, qapp) -> None:
    button = _more_button(window)
    for _ in range(3):
        button.click()
        qapp.processEvents()
    assert len(_menus(window)) == 1


def test_escape_closes_the_menu(window, qapp) -> None:
    menu = _open_more(window, qapp)
    _press_escape(menu)
    qapp.processEvents()
    assert not menu.isVisible()


def test_menu_is_a_popup_configured_for_native_dismissal(window, qapp) -> None:
    # Outside-click and More-while-open dismissal rely on Qt's native popup grab, which the
    # offscreen platform does not simulate; this asserts the configuration that enables it.
    menu = _open_more(window, qapp)
    assert menu.windowFlags() & Qt.WindowType.Popup
    assert menu.testAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
    _press_escape(menu)


def test_settings_action_closes_menu_and_routes_through_open_settings(window, qapp, monkeypatch, no_dialog_exec) -> None:
    calls: list[str] = []
    real_open = window.open_settings

    def spy() -> None:
        calls.append("open_settings")
        real_open()

    monkeypatch.setattr(window, "open_settings", spy)
    menu = _open_more(window, qapp)
    menu.settings_action().trigger()
    qapp.processEvents()

    assert not menu.isVisible()
    assert calls == ["open_settings"]
    assert window._current_module_key == "settings"
    assert no_dialog_exec == []


def test_settings_opens_without_new_top_level_windows(window, qapp, no_dialog_exec) -> None:
    menu = _open_more(window, qapp)
    before = set(QApplication.topLevelWidgets())
    menu.settings_action().trigger()
    qapp.processEvents()

    # Qt lazily creates hidden popup containers for combo boxes; only visible new windows matter here.
    new_visible = {w for w in set(QApplication.topLevelWidgets()) - before if w.isVisible()}
    assert new_visible == set()
    assert not any(isinstance(w, QDialog) for w in QApplication.topLevelWidgets())
    assert QApplication.activeModalWidget() is None
    assert no_dialog_exec == []


# --- routing, Back, and page state ---------------------------------------------------

def test_back_returns_to_the_previous_main_page(window, qapp) -> None:
    window.select_module("test")
    qapp.processEvents()
    menu = _open_more(window, qapp)
    menu.settings_action().trigger()
    qapp.processEvents()
    assert window._current_module_key == "settings"

    window.go_back()
    qapp.processEvents()
    assert window._current_module_key == "test"


def test_open_settings_is_noop_when_already_in_settings(window, qapp) -> None:
    window.open_settings()
    settings_page = window.content_area.current_page()
    history_before = window._history.can_go_back
    window.open_settings()
    qapp.processEvents()
    assert window.content_area.current_page() is settings_page
    assert window._history.can_go_back == history_before
    assert window._current_module_key == "settings"


def test_previous_page_instance_survives_settings_round_trip(window, qapp) -> None:
    window.select_module("test")
    qapp.processEvents()
    test_page = window.content_area.current_page()

    window.open_settings()
    qapp.processEvents()
    settings_page = window.content_area.current_page()
    assert isinstance(settings_page, SettingsPage)

    window.go_back()
    qapp.processEvents()
    assert window.content_area.current_page() is test_page

    window.open_settings()
    qapp.processEvents()
    assert window.content_area.current_page() is settings_page


# --- Settings internals and shortcut ---------------------------------------------------

def test_general_appearance_and_privacy_sections_open_in_page(window, qapp, memory_privacy, no_dialog_exec) -> None:
    window.open_settings()
    qapp.processEvents()
    page = window.content_area.current_page()
    assert page.show_section("general")
    assert page.show_section("appearance")
    assert page.show_section("privacy")
    page.open_target("privacy", "excel")
    qapp.processEvents()

    privacy = page._pages["privacy"]._page
    assert privacy.window() is window
    assert page._current == "privacy"
    assert no_dialog_exec == []


def test_settings_shortcut_uses_open_settings(window, qapp, monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(window, "open_settings", lambda: calls.append("open_settings"))
    settings = window.title_bar.settings_action()
    assert settings.shortcut() == QKeySequence("Ctrl+,")
    assert settings in window.actions()
    settings.trigger()
    assert calls == ["open_settings"]


def test_ctrl_comma_key_press_opens_settings(window, qapp) -> None:
    window.activateWindow()
    qapp.processEvents()
    QTest.keySequence(window, QKeySequence("Ctrl+,"))
    qapp.processEvents()
    assert window._current_module_key == "settings"


def test_former_app_bar_slot_shortcut_no_longer_opens_settings(window, qapp) -> None:
    window.select_module("test")
    qapp.processEvents()
    shortcut = next(s for s in window.findChildren(QShortcut) if QKeySequence(s.key()).toString() == "Ctrl+5")
    shortcut.activated.emit()
    qapp.processEvents()
    assert window._current_module_key == "test"


def test_app_bar_slot_shortcuts_stay_bound_and_menu_keys_are_not_duplicated(window) -> None:
    keys = {s.key().toString() for s in window.findChildren(QShortcut)}
    assert {f"Ctrl+{n}" for n in range(1, 10)} <= keys
    # Menu-owned shortcuts are bound once, by their QAction; a second QShortcut would make Qt drop both.
    assert "Ctrl+," not in keys
    assert "Ctrl+Shift+T" not in keys


# --- Pin window on top ---------------------------------------------------------------

_FRAMELESS = Qt.WindowType.FramelessWindowHint


def _on_top(win: MainWindow) -> bool:
    return is_window_always_on_top(win)


def test_pin_item_is_checkable_and_starts_unpinned(window) -> None:
    pin = window.title_bar.pin_action()
    assert pin.text() == "Pin window on top"
    assert pin.isCheckable()
    assert pin.isChecked() is False
    assert window.always_on_top is False
    assert not _on_top(window)
    assert pin.shortcut() == QKeySequence("Ctrl+Shift+T")


def test_pin_menu_item_is_compact_and_wide_enough(window, qapp) -> None:
    # Offscreen runs have no system fonts, so the upper width bound is verified manually on Windows.
    menu = _open_more(window, qapp)
    # Styles only this menu, so the app-wide stylesheet does not leak into other test modules.
    menu.setStyleSheet(build_stylesheet(DARK_TOKENS, METRICS))
    menu.ensurePolished()
    menu.adjustSize()
    qapp.processEvents()
    assert 260 <= menu.minimumWidth() <= 280
    # Content wins over the compact target, so the width is never below the size hint or the minimum.
    assert menu.width() >= menu.minimumWidth()
    assert menu.width() >= menu.sizeHint().width()
    fm = menu.fontMetrics()
    for action in menu.actions():
        if action.isSeparator():
            continue
        # Lower bound for label plus shortcut; icon and padding only add to it.
        required = fm.horizontalAdvance(action.text()) + fm.horizontalAdvance(action.shortcut().toString())
        assert menu.width() >= required, action.text()
    # Target row height is 36-40 px on Windows fonts (verified manually); here it checks that the 10 px vertical padding applies.
    for action in menu.actions():
        assert menu.actionGeometry(action).height() >= menu.fontMetrics().height() + 20, action.text()
    _press_escape(menu)


def test_pin_click_routes_through_toggle_and_updates_state(window, qapp, monkeypatch, no_dialog_exec) -> None:
    calls: list[str] = []
    real_toggle = window.toggle_always_on_top

    def spy() -> None:
        calls.append("toggle_always_on_top")
        real_toggle()

    monkeypatch.setattr(window, "toggle_always_on_top", spy)
    menu = _open_more(window, qapp)
    pin = menu.pin_action()
    pin.trigger()
    qapp.processEvents()

    assert calls == ["toggle_always_on_top"]
    assert not menu.isVisible()
    assert window.always_on_top is True
    assert pin.isChecked() is True
    assert _on_top(window)
    assert window.windowFlags() & _FRAMELESS
    assert no_dialog_exec == []


def test_pin_toggled_twice_returns_to_normal_stacking(window, qapp) -> None:
    pin = window.title_bar.pin_action()
    pin.trigger()
    qapp.processEvents()
    pin.trigger()
    qapp.processEvents()
    assert window.always_on_top is False
    assert pin.isChecked() is False
    assert not _on_top(window)


def test_reopened_menu_reflects_window_pin_state(window, qapp) -> None:
    window.title_bar.pin_action().trigger()
    qapp.processEvents()
    menu = _open_more(window, qapp)
    assert menu.pin_action().isChecked() is True
    _press_escape(menu)
    qapp.processEvents()


def test_ctrl_shift_t_key_press_uses_same_toggle_path(window, qapp, monkeypatch) -> None:
    calls: list[str] = []
    real_toggle = window.toggle_always_on_top

    def spy() -> None:
        calls.append("toggle_always_on_top")
        real_toggle()

    monkeypatch.setattr(window, "toggle_always_on_top", spy)
    window.activateWindow()
    qapp.processEvents()
    QTest.keySequence(window, QKeySequence("Ctrl+Shift+T"))
    qapp.processEvents()

    assert calls == ["toggle_always_on_top"]
    assert window.always_on_top is True
    assert window.title_bar.pin_action().isChecked() is True


def test_pin_toggle_keeps_module_page_and_history(window, qapp) -> None:
    window.select_module("test")
    qapp.processEvents()
    page = window.content_area.current_page()
    can_go_back = window._history.can_go_back

    window.toggle_always_on_top()
    qapp.processEvents()
    window.toggle_always_on_top()
    qapp.processEvents()

    assert window._current_module_key == "test"
    assert window.content_area.current_page() is page
    assert window._history.can_go_back == can_go_back


def test_pin_toggle_keeps_normal_geometry(window, qapp) -> None:
    window.resize(1000, 700)
    window.move(120, 90)
    qapp.processEvents()
    before = window.geometry()

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.isVisible()
    assert window.geometry() == before

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.isVisible()
    assert window.geometry() == before


def test_pin_toggle_keeps_maximized_state(window, qapp) -> None:
    window.showMaximized()
    qapp.processEvents()

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.isMaximized()
    assert _on_top(window)

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.isMaximized()
    assert not _on_top(window)


def test_pin_chosen_while_minimized_applies_on_restore(window, qapp) -> None:
    window.showMinimized()
    qapp.processEvents()

    window.toggle_always_on_top()
    qapp.processEvents()
    assert window.always_on_top is True
    assert window.title_bar.pin_action().isChecked() is True
    assert not _on_top(window)

    window.showNormal()
    qapp.processEvents()
    assert not window.isMinimized()
    assert _on_top(window)


# --- Title-bar pin indicator -----------------------------------------------------------

def _pin_indicator(win: MainWindow) -> QPushButton:
    button = win.title_bar.findChild(QPushButton, "pinButton")
    assert button is not None
    return button


def _visible_top_levels() -> set:
    return {w for w in QApplication.topLevelWidgets() if w.isVisible()}


def test_pin_indicator_is_in_title_bar_and_hidden_by_default(window) -> None:
    indicator = _pin_indicator(window)
    assert indicator.parent() is window.title_bar
    assert indicator.isHidden()
    assert not indicator.isVisible()
    assert window.always_on_top is False
    assert window.title_bar.pin_action().isChecked() is False


def test_more_pin_shows_indicator_and_checks_more_item(window, qapp) -> None:
    menu = _open_more(window, qapp)
    menu.pin_action().trigger()
    qapp.processEvents()
    assert _pin_indicator(window).isVisible()
    assert window.title_bar.pin_action().isChecked() is True


def test_indicator_click_unpins_hides_itself_and_unchecks_more(window, qapp) -> None:
    window.toggle_always_on_top()
    qapp.processEvents()
    indicator = _pin_indicator(window)
    assert indicator.isVisible()

    indicator.click()
    qapp.processEvents()
    assert window.always_on_top is False
    assert not _on_top(window)
    assert indicator.isHidden()
    assert window.title_bar.pin_action().isChecked() is False


def test_ctrl_shift_t_keeps_indicator_in_sync_both_ways(window, qapp) -> None:
    window.activateWindow()
    qapp.processEvents()
    indicator = _pin_indicator(window)

    QTest.keySequence(window, QKeySequence("Ctrl+Shift+T"))
    qapp.processEvents()
    assert indicator.isVisible()
    assert window.title_bar.pin_action().isChecked() is True

    QTest.keySequence(window, QKeySequence("Ctrl+Shift+T"))
    qapp.processEvents()
    assert indicator.isHidden()
    assert window.title_bar.pin_action().isChecked() is False


def test_indicator_tooltip_and_accessible_name(window) -> None:
    indicator = _pin_indicator(window)
    assert indicator.toolTip() == "Unpin window (Ctrl+Shift+T)"
    assert indicator.accessibleName() == "Unpin window"


def test_more_and_pin_buttons_share_the_title_action_size(window) -> None:
    more = _more_button(window)
    indicator = _pin_indicator(window)
    assert more.size() == indicator.size()
    assert more.width() == METRICS.title_action_size
    assert 30 <= more.width() <= 32


def test_pin_item_shows_pin_icon_and_refreshes_it_when_checked(window, qapp) -> None:
    pin = window.title_bar.pin_action()
    assert not pin.icon().isNull()
    unpinned_key = pin.icon().cacheKey()
    pin.trigger()
    qapp.processEvents()
    assert pin.icon().cacheKey() != unpinned_key
    assert not pin.icon().isNull()


def test_pin_toggle_does_not_change_window_flags_or_hide_the_window(window, qapp, monkeypatch) -> None:
    qapp.processEvents()
    flags_before = window.windowFlags()
    hide_calls: list[str] = []
    monkeypatch.setattr(window, "hide", lambda: hide_calls.append("hide"))
    monkeypatch.setattr(window, "setWindowFlags", lambda *_a, **_k: pytest.fail("setWindowFlags must not run for the pin"))

    window.toggle_always_on_top()
    qapp.processEvents()
    window.toggle_always_on_top()
    qapp.processEvents()

    assert hide_calls == []
    assert window.isVisible()
    assert window.windowFlags() == flags_before


def test_indicator_sits_before_more_button_with_matching_size(window, qapp) -> None:
    window.toggle_always_on_top()
    qapp.processEvents()
    indicator = _pin_indicator(window)
    more = _more_button(window)
    assert indicator.geometry().right() < more.geometry().left()
    assert indicator.size() == more.size()
    assert 28 <= indicator.width() <= 32


def test_repeated_toggles_never_duplicate_indicator(window, qapp) -> None:
    for _ in range(4):
        window.toggle_always_on_top()
        qapp.processEvents()
    assert len(window.title_bar.findChildren(QPushButton, "pinButton")) == 1
    assert _pin_indicator(window).isHidden()


def test_hidden_indicator_leaves_no_gap_in_title_bar(window, qapp) -> None:
    qapp.processEvents()
    more = _more_button(window)
    search = window.title_bar.search_box
    more_x = more.mapTo(window.title_bar, QPoint(0, 0)).x()
    search_width = search.width()

    window.toggle_always_on_top()
    qapp.processEvents()
    window.toggle_always_on_top()
    qapp.processEvents()

    assert _pin_indicator(window).isHidden()
    assert more.mapTo(window.title_bar, QPoint(0, 0)).x() == more_x
    assert search.width() == search_width


def test_more_button_still_opens_menu_while_pinned(window, qapp) -> None:
    window.toggle_always_on_top()
    qapp.processEvents()
    menu = _open_more(window, qapp)
    actions = [a for a in menu.actions() if not a.isSeparator()]
    assert [a.text() for a in actions] == ["Pin window on top", "Settings"]
    assert actions[0].isChecked() is True
    assert 260 <= menu.minimumWidth() <= 280
    _press_escape(menu)


def test_always_on_top_changed_signal_emits_only_on_real_changes(window, qapp) -> None:
    received: list[bool] = []
    window.alwaysOnTopChanged.connect(received.append)

    window.toggle_always_on_top()
    window.toggle_always_on_top()
    window.set_always_on_top(False)
    qapp.processEvents()
    assert received == [True, False]


def test_indicator_unpin_keeps_module_page_and_history(window, qapp) -> None:
    window.select_module("test")
    qapp.processEvents()
    page = window.content_area.current_page()
    can_go_back = window._history.can_go_back

    window.toggle_always_on_top()
    qapp.processEvents()
    _pin_indicator(window).click()
    qapp.processEvents()

    assert window._current_module_key == "test"
    assert window.content_area.current_page() is page
    assert window._history.can_go_back == can_go_back


def test_indicator_unpin_keeps_normal_geometry(window, qapp) -> None:
    window.resize(1000, 700)
    window.move(120, 90)
    qapp.processEvents()
    before = window.geometry()

    window.toggle_always_on_top()
    qapp.processEvents()
    _pin_indicator(window).click()
    qapp.processEvents()
    assert window.isVisible()
    assert window.geometry() == before


def test_indicator_unpin_keeps_maximized_state(window, qapp) -> None:
    window.showMaximized()
    qapp.processEvents()

    window.toggle_always_on_top()
    qapp.processEvents()
    _pin_indicator(window).click()
    qapp.processEvents()
    assert window.isMaximized()
    assert not _on_top(window)


def test_indicator_pin_and_unpin_open_no_new_windows(window, qapp, no_dialog_exec) -> None:
    before = _visible_top_levels()
    window.toggle_always_on_top()
    qapp.processEvents()
    _pin_indicator(window).click()
    qapp.processEvents()
    assert _visible_top_levels() == before
    assert QApplication.activeModalWidget() is None
    assert no_dialog_exec == []
