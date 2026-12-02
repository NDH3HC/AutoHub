"""Privacy password-management guards: no modal APIs, no extra windows, no draft text recoverable by undo, and Settings navigation.

Uses in-memory credential stores, so no real Windows credentials are touched.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QVBoxLayout, QWidget

from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.settings.module import privacy_search_entries
from app.settings.pages import GeneralPage, SettingsPage
from app.settings.privacy.lazy_privacy import LazyPrivacyPage
from app.settings.privacy.privacy_page import PrivacyPage
from app.settings.store import SettingsStore

SENTINEL = "PrivacySecret_Undo_7319"


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


class MemoryBackend:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def write(self, target: str, secret: str) -> None:
        self.data[target] = secret

    def read(self, target: str) -> str | None:
        return self.data.get(target)

    def delete(self, target: str) -> None:
        self.data.pop(target, None)


class MemoryOrder:
    def __init__(self) -> None:
        self.ids: list[str] = []

    def load_ids(self) -> list[str]:
        return list(self.ids)

    def save_ids(self, ids) -> None:  # noqa: ANN001
        self.ids = list(ids)


def _store() -> ExcelPasswordCredentialStore:
    return ExcelPasswordCredentialStore(MemoryBackend(), MemoryOrder())


def _secrets(store: ExcelPasswordCredentialStore) -> list[str]:
    return [store.read_excel_password(i) for i in store.list_excel_passwords()]


def _top_levels() -> set[QWidget]:
    return set(QApplication.topLevelWidgets())


def _assert_no_modal_or_new_window(calls: list[str], before: set[QWidget]) -> None:
    assert calls == []
    assert QApplication.activeModalWidget() is None
    new = _top_levels() - before
    assert not new, f"new top-level widgets: {sorted(type(w).__name__ for w in new)}"


def _assert_contained(host: QWidget, settings: SettingsPage, privacy: PrivacyPage, manager: QWidget) -> None:
    assert manager.isWindow() is False
    assert manager.window() is host
    assert settings._current == "privacy"
    assert settings.sidebar._selected == "privacy"
    assert privacy._stack.currentWidget() is privacy._child_host


@pytest.fixture
def no_modal(monkeypatch):
    """Records and fails any modal call. Scoped to the Privacy flows that use this fixture."""
    calls: list[str] = []

    def guard(name: str):
        def fail(*_args, **_kwargs):
            calls.append(name)
            raise AssertionError(f"{name} must not be used by Privacy password management")

        return fail

    for name in ("question", "information", "warning", "critical", "about"):
        monkeypatch.setattr(QMessageBox, name, guard(f"QMessageBox.{name}"))
    for owner in (QMessageBox, QDialog):
        for name in ("exec", "exec_"):
            monkeypatch.setattr(owner, name, guard(f"{owner.__name__}.{name}"))
    return calls


@pytest.fixture
def settings_host(qapp, tmp_path):
    excel = _store()
    powerpoint = _store()
    host = QWidget()
    host.resize(1100, 760)
    settings = SettingsPage("general")
    general_store = SettingsStore(QSettings(str(tmp_path / "general.ini"), QSettings.Format.IniFormat))
    settings.register_settings_page("general", "General", "general", GeneralPage(settings, store=general_store))
    privacy = LazyPrivacyPage(lambda parent: PrivacyPage(excel, parent, powerpoint_store=powerpoint), settings)
    settings.register_settings_page("privacy", "Privacy", "lock", privacy)
    settings.register_search_entries(privacy_search_entries())
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(settings)
    host.show()
    qapp.processEvents()
    yield host, settings, excel, powerpoint
    host.deleteLater()
    qapp.processEvents()


def _open_privacy(settings: SettingsPage) -> PrivacyPage:
    assert settings.show_section("privacy")
    lazy = settings._pages["privacy"]
    return lazy._page


# --- no modal and no secondary window ---------------------------------------------

def test_excel_manager_opens_in_settings_content_without_modal(settings_host, no_modal, qapp) -> None:
    host, settings, _excel, _pp = settings_host
    privacy = _open_privacy(settings)
    before = _top_levels()
    privacy._excel_card._action.click()
    qapp.processEvents()
    assert privacy._manager is not None
    _assert_contained(host, settings, privacy, privacy._manager)
    _assert_no_modal_or_new_window(no_modal, before)


def test_powerpoint_manager_opens_in_settings_content_without_modal(settings_host, no_modal, qapp) -> None:
    host, settings, _excel, _pp = settings_host
    privacy = _open_privacy(settings)
    before = _top_levels()
    privacy._powerpoint_card._action.click()
    qapp.processEvents()
    assert privacy._manager is not None
    assert privacy._manager_card is privacy._powerpoint_card
    _assert_contained(host, settings, privacy, privacy._manager)
    _assert_no_modal_or_new_window(no_modal, before)


def test_add_remove_keep_confirm_and_save_create_no_modal_or_window(settings_host, no_modal, qapp) -> None:
    host, settings, excel, _pp = settings_host
    excel.add_excel_password("first-value")
    excel.add_excel_password("second-value")
    privacy = _open_privacy(settings)
    before = _top_levels()
    privacy._excel_card._action.click()
    qapp.processEvents()
    manager = privacy._manager

    manager._rows[0]._remove.click()
    assert manager._pending_remove is manager._rows[0]
    manager._remove_keep.click()
    assert manager._pending_remove is None
    assert len(manager._rows) == 2

    manager._rows[0]._remove.click()
    manager._remove_confirm.click()
    assert len(manager._rows) == 1

    manager._add.click()
    manager._rows[-1].edit.setText("third-value")
    manager._save.click()
    qapp.processEvents()

    assert _secrets(excel) == ["second-value", "third-value"]
    assert privacy._manager is None
    _assert_no_modal_or_new_window(no_modal, before)


def test_cancel_and_breadcrumb_create_no_modal_or_window(settings_host, no_modal, qapp) -> None:
    _host, settings, excel, _pp = settings_host
    excel.add_excel_password("base-value")
    privacy = _open_privacy(settings)
    before = _top_levels()

    privacy._excel_card._action.click()
    qapp.processEvents()
    privacy._manager._rows[0].edit.setText("changed-value")
    privacy._manager._cancel.click()
    qapp.processEvents()
    assert privacy._manager is None

    privacy._excel_card._action.click()
    qapp.processEvents()
    privacy._manager._crumb_link.click()
    qapp.processEvents()
    assert privacy._manager is None

    assert _secrets(excel) == ["base-value"]
    _assert_no_modal_or_new_window(no_modal, before)


def test_dirty_leave_and_escape_use_in_page_prompt_without_modal(settings_host, no_modal, qapp) -> None:
    _host, settings, excel, _pp = settings_host
    excel.add_excel_password("base-value")
    privacy = _open_privacy(settings)
    before = _top_levels()

    privacy._excel_card._action.click()
    qapp.processEvents()
    manager = privacy._manager
    manager._rows[0].edit.setText("changed-value")
    manager._crumb_link.click()
    qapp.processEvents()
    assert manager._unsaved_bar.isVisible() is True
    assert privacy._manager is manager

    QTest.keyClick(manager._rows[0].edit, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert privacy._manager is manager
    manager._prompt_discard.click()
    qapp.processEvents()
    assert privacy._manager is None
    assert _secrets(excel) == ["base-value"]

    privacy._excel_card._action.click()
    qapp.processEvents()
    QTest.keyClick(privacy._manager._rows[0].edit, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert privacy._manager is None
    _assert_no_modal_or_new_window(no_modal, before)


def test_search_navigation_opens_powerpoint_manager_without_modal(settings_host, no_modal, qapp) -> None:
    host, settings, _excel, _pp = settings_host
    settings.sidebar._search.setText("powerpoint")
    qapp.processEvents()
    before = _top_levels()

    settings.sidebar._results_layout.itemAt(0).widget().click()
    qapp.processEvents()

    privacy = settings._pages["privacy"]._page
    assert privacy._manager is not None
    assert privacy._manager_card is privacy._powerpoint_card
    _assert_contained(host, settings, privacy, privacy._manager)
    _assert_no_modal_or_new_window(no_modal, before)


# --- Escape priority ----------------------------------------------------------------

def test_escape_cancels_pending_removal_before_leaving(settings_host, no_modal, qapp) -> None:
    host, settings, excel, _pp = settings_host
    excel.add_excel_password("first-value")
    excel.add_excel_password("second-value")
    privacy = _open_privacy(settings)
    before = _top_levels()
    privacy._excel_card._action.click()
    qapp.processEvents()
    manager = privacy._manager

    manager._rows[0]._remove.click()
    QTest.keyClick(manager._rows[1].edit, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert manager._pending_remove is None
    assert privacy._manager is manager
    assert len(manager._rows) == 2

    QTest.keyClick(manager._rows[1].edit, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert privacy._manager is None
    _assert_no_modal_or_new_window(no_modal, before)


def test_editor_claims_escape_shortcut_override(settings_host, qapp) -> None:
    _host, settings, excel, _pp = settings_host
    excel.add_excel_password("base-value")
    privacy = _open_privacy(settings)
    privacy._excel_card._action.click()
    qapp.processEvents()
    edit = privacy._manager._rows[0].edit

    override = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(edit, override)
    assert override.isAccepted() is True


# --- pending removal and sidebar navigation --------------------------------------------

def test_pending_removal_blocks_first_sidebar_navigation_then_second_follows_leave(settings_host, no_modal, qapp) -> None:
    _host, settings, excel, _pp = settings_host
    excel.add_excel_password("first-value")
    excel.add_excel_password("second-value")
    privacy = _open_privacy(settings)
    privacy._excel_card._action.click()
    qapp.processEvents()
    manager = privacy._manager
    manager._rows[0]._remove.click()
    assert manager._pending_remove is not None

    settings.sidebar.select("general")
    qapp.processEvents()
    assert settings._current == "privacy"
    assert settings.sidebar._selected == "privacy"
    assert manager._pending_remove is None
    assert manager._remove_bar.isVisible() is False
    assert len(manager._rows) == 2

    settings.sidebar.select("general")
    qapp.processEvents()
    assert settings._current == "general"
    assert privacy._manager is None
    assert _secrets(excel) == ["first-value", "second-value"]
    assert no_modal == []


def test_dirty_editor_blocks_sidebar_navigation_until_discarded(settings_host, no_modal, qapp) -> None:
    _host, settings, excel, _pp = settings_host
    excel.add_excel_password("base-value")
    privacy = _open_privacy(settings)
    privacy._excel_card._action.click()
    qapp.processEvents()
    manager = privacy._manager
    manager._rows[0].edit.setText("changed-value")

    settings.sidebar.select("general")
    qapp.processEvents()
    assert settings._current == "privacy"
    assert manager._unsaved_bar.isVisible() is True

    manager._prompt_discard.click()
    qapp.processEvents()
    settings.sidebar.select("general")
    qapp.processEvents()
    assert settings._current == "general"
    assert _secrets(excel) == ["base-value"]
    assert no_modal == []


# --- undo history must not restore draft text ---------------------------------------------

def _type_draft(edit) -> None:  # noqa: ANN001
    """Type an unsaved draft. Qt records the insert in undo history.

    Erasing the draft with backspace drops that history entry, so the draft is kept as typed.
    """
    edit.setCursorPosition(len(edit.text()))
    edit.insert(SENTINEL)


def _contains_sentinel(edit) -> bool:  # noqa: ANN001
    """Walks every undo and redo step and reports only whether the sentinel appeared."""
    found = SENTINEL in edit.text()
    while edit.isUndoAvailable():
        edit.undo()
        found = found or SENTINEL in edit.text()
    while edit.isRedoAvailable():
        edit.redo()
        found = found or SENTINEL in edit.text()
    return found


# Each route asks to leave a dirty editor; the in-page prompt then discards the draft.
DISCARD_ROUTES = {
    "back": lambda m: m._crumb_link.click(),
    "esc": lambda m: QTest.keyClick(m._rows[0].edit, Qt.Key.Key_Escape),
    "request_leave": lambda m: m.request_leave(),
}


@pytest.mark.parametrize("route", list(DISCARD_ROUTES))
def test_undo_cannot_restore_discarded_draft(route, qapp) -> None:
    store = _store()
    store.add_excel_password("base-value")
    page = PrivacyPage(store)
    page.open_manager()
    manager = page._manager
    edit = manager._rows[0].edit
    _type_draft(edit)

    DISCARD_ROUTES[route](manager)
    assert page._manager is manager, "dirty editor must prompt before leaving"
    manager._prompt_discard.click()
    qapp.processEvents()

    assert page._manager is None
    leaked = _contains_sentinel(edit)
    assert leaked is False, f"undo restored discarded draft text via {route}"
    assert _secrets(store) == ["base-value"]
    page.deleteLater()
    qapp.processEvents()


def test_cancel_discards_draft_immediately_and_undo_cannot_restore_it(qapp) -> None:
    # Cancel is the explicit discard action: it leaves without the prompt.
    store = _store()
    store.add_excel_password("base-value")
    page = PrivacyPage(store)
    page.open_manager()
    manager = page._manager
    edit = manager._rows[0].edit
    _type_draft(edit)

    manager._cancel.click()
    qapp.processEvents()

    assert page._manager is None
    leaked = _contains_sentinel(edit)
    assert leaked is False, "undo restored draft text after Cancel"
    assert _secrets(store) == ["base-value"]
    page.deleteLater()
    qapp.processEvents()


def test_rebuilt_editor_starts_clean_after_discarding_draft(qapp) -> None:
    store = _store()
    store.add_excel_password("base-value")
    page = PrivacyPage(store)
    page.open_manager()
    first = page._manager
    _type_draft(first._rows[0].edit)
    first._cancel.click()
    qapp.processEvents()

    page.open_manager()
    rebuilt = page._manager
    edit = rebuilt._rows[0].edit
    assert edit.text() == "base-value"
    assert edit.isUndoAvailable() is False
    assert rebuilt.is_dirty() is False
    leaked = _contains_sentinel(edit)
    assert leaked is False, "rebuilt editor carried undo history from the previous session"
    page.deleteLater()
    qapp.processEvents()
