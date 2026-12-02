"""In-page navigation for Settings > Privacy > Manage workbook passwords.

The manager must live inside the Privacy page: no QDialog, no modal exec(), no separate top-level window.
Uses an in-memory credential store, so no real Windows credentials are touched.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QWidget

from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.settings.privacy.excel_password_manager import ExcelPasswordManager
from app.settings.privacy.privacy_page import PrivacyPage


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


@pytest.fixture
def store() -> ExcelPasswordCredentialStore:
    return ExcelPasswordCredentialStore(MemoryBackend(), MemoryOrder())


@pytest.fixture
def page(store, qapp):
    privacy = PrivacyPage(store)
    privacy.resize(900, 700)
    privacy.show()
    qapp.processEvents()
    yield privacy
    privacy.deleteLater()
    qapp.processEvents()


def _open(page: PrivacyPage, qapp) -> ExcelPasswordManager:  # noqa: ANN001
    page.open_manager()
    qapp.processEvents()
    manager = page._manager
    assert manager is not None
    return manager


def _visible_top_levels() -> int:
    return sum(1 for w in QApplication.topLevelWidgets() if w.isVisible())


def _secrets(store: ExcelPasswordCredentialStore) -> list[str]:
    return [store.read_excel_password(i) for i in store.list_excel_passwords()]


def test_manage_opens_editor_inside_privacy_page_without_a_window(page, qapp) -> None:
    before = _visible_top_levels()
    manager = _open(page, qapp)
    after = _visible_top_levels()

    assert isinstance(manager, QWidget)
    assert not isinstance(manager, QDialog)
    assert manager.isWindow() is False
    assert page._stack.currentWidget() is page._child_host
    assert manager.isVisibleTo(page)
    assert after == before


def test_breadcrumb_and_page_title_are_shown(page, qapp) -> None:
    manager = _open(page, qapp)
    assert manager._crumb_link.text() == "Privacy"
    assert manager._text.page_title == "Manage workbook passwords"
    assert manager._crumb_link.objectName() == "breadcrumbLink"


def test_back_on_clean_page_returns_to_overview_without_saving(page, store, qapp) -> None:
    store.add_excel_password("kept-value")
    manager = _open(page, qapp)
    manager._crumb_link.click()
    qapp.processEvents()

    assert page._stack.currentWidget() is page._overview
    assert page._manager is None
    assert manager.saved is False
    assert len(store.list_excel_passwords()) == 1


def test_back_with_unsaved_changes_shows_prompt_and_keeps_page(page, store, qapp) -> None:
    store.add_excel_password("kept-value")
    manager = _open(page, qapp)
    manager._add_row()
    manager._rows[-1].edit.setText("pending-value")
    qapp.processEvents()

    manager.request_leave()
    qapp.processEvents()

    assert manager._unsaved_bar.isVisible() is True
    assert page._stack.currentWidget() is page._child_host
    assert page._manager is manager
    assert len(store.list_excel_passwords()) == 1


def test_discard_from_unsaved_prompt_returns_and_writes_nothing(page, store, qapp) -> None:
    store.add_excel_password("kept-value")
    manager = _open(page, qapp)
    manager._rows[0].edit.setText("changed-value")
    manager.request_leave()
    manager._prompt_discard.click()
    qapp.processEvents()

    assert page._stack.currentWidget() is page._overview
    assert len(store.list_excel_passwords()) == 1
    assert "kept-value" in _secrets(store)
    assert "changed-value" not in _secrets(store)


def test_cancel_prompt_keeps_editing_in_place(page, store, qapp) -> None:
    store.add_excel_password("kept-value")
    manager = _open(page, qapp)
    manager._rows[0].edit.setText("changed-value")
    manager.request_leave()
    manager._prompt_cancel.click()
    qapp.processEvents()

    assert manager._unsaved_bar.isVisible() is False
    assert page._stack.currentWidget() is page._child_host
    assert manager._rows[0].edit.text() == "changed-value"


def test_save_writes_store_and_returns_with_notice(page, store, qapp) -> None:
    manager = _open(page, qapp)
    manager._add_row()
    manager._rows[-1].edit.setText("saved-value")
    qapp.processEvents()
    manager._save.click()
    qapp.processEvents()

    assert manager.saved is True
    assert "saved-value" in _secrets(store)
    assert page._stack.currentWidget() is page._overview
    assert page._excel_card._notice.isVisible() is True


def test_footer_cancel_leaves_without_writing(page, store, qapp) -> None:
    manager = _open(page, qapp)
    manager._add_row()
    manager._rows[-1].edit.setText("never-saved")
    qapp.processEvents()
    cancel = manager._cancel
    assert isinstance(cancel, QPushButton)
    cancel.click()
    qapp.processEvents()

    assert page._stack.currentWidget() is page._overview
    assert store.list_excel_passwords() == []


def test_plaintext_is_cleared_when_leaving(page, store, qapp) -> None:
    store.add_excel_password("secret-value")
    manager = _open(page, qapp)
    edit = manager._rows[0].edit
    manager._crumb_link.click()
    qapp.processEvents()

    assert edit.text() == ""
    assert manager._rows == []
    assert manager._ids == []


def test_reopen_after_leave_builds_fresh_editor(page, store, qapp) -> None:
    store.add_excel_password("first-value")
    _open(page, qapp)._crumb_link.click()
    qapp.processEvents()

    manager = _open(page, qapp)
    assert manager is not None
    assert manager._rows[0].edit.text() == "first-value"
    assert page._stack.currentWidget() is page._child_host
