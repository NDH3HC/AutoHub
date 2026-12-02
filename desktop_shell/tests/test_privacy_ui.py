"""Privacy UI behavior: masking, reveal, ordering, validation, cancel, removal confirmation, and redaction.

Uses an in-memory credential store, so no real Windows credentials are touched.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMessageBox

from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.settings.privacy import excel_password_manager as manager_module
from app.settings.privacy.excel_password_manager import ExcelPasswordManager
from app.settings.privacy.privacy_page import PrivacyPage, status_text


@pytest.fixture(scope="module")
def qapp():
    # Widget tests need a QApplication. Worker tests create a QCoreApplication first; reusing that
    # instance for widgets is undefined in Qt and crashes the process, so skip rather than run on it.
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


def _rows(dialog: ExcelPasswordManager) -> list:
    return list(dialog._rows)


# --- masking and reveal -----------------------------------------------------------

def test_every_password_field_is_masked_by_default(store, qapp) -> None:
    store.add_excel_password("first-value")
    store.add_excel_password("second-value")
    dialog = ExcelPasswordManager(store)
    try:
        assert len(_rows(dialog)) == 2
        assert all(row.edit.echoMode() == QLineEdit.EchoMode.Password for row in _rows(dialog))
    finally:
        dialog.deleteLater()


def test_revealing_one_row_hides_all_others(store, qapp) -> None:
    store.add_excel_password("first-value")
    store.add_excel_password("second-value")
    dialog = ExcelPasswordManager(store)
    try:
        first, second = _rows(dialog)
        first._reveal.setChecked(True)
        assert first.edit.echoMode() == QLineEdit.EchoMode.Normal
        second._reveal.setChecked(True)
        assert second.edit.echoMode() == QLineEdit.EchoMode.Normal
        assert first.edit.echoMode() == QLineEdit.EchoMode.Password
        assert not first.is_revealed()
    finally:
        dialog.deleteLater()


def test_reopening_manager_returns_all_fields_to_masked(store, qapp) -> None:
    store.add_excel_password("first-value")
    dialog = ExcelPasswordManager(store)
    _rows(dialog)[0]._reveal.setChecked(True)
    dialog.cancel()
    dialog.deleteLater()
    reopened = ExcelPasswordManager(store)
    try:
        assert all(row.edit.echoMode() == QLineEdit.EchoMode.Password for row in _rows(reopened))
    finally:
        reopened.deleteLater()


def test_tooltips_and_accessible_names_never_contain_password_text(store, qapp) -> None:
    secret = "tooltip-secret-marker"
    store.add_excel_password(secret)
    dialog = ExcelPasswordManager(store)
    try:
        row = _rows(dialog)[0]
        for widget in (row, row._reveal, row._up, row._down, row._remove, row.edit):
            assert secret not in widget.toolTip()
            assert secret not in widget.accessibleName()
        row._reveal.setChecked(True)
        assert secret not in row._reveal.toolTip()
        assert secret not in row._reveal.accessibleName()
    finally:
        dialog.deleteLater()


# --- ordering ------------------------------------------------------------------

def test_first_row_cannot_move_up_and_last_row_cannot_move_down(store, qapp) -> None:
    store.add_excel_password("first-value")
    store.add_excel_password("second-value")
    store.add_excel_password("third-value")
    dialog = ExcelPasswordManager(store)
    try:
        rows = _rows(dialog)
        assert rows[0]._up.isEnabled() is False
        assert rows[0]._down.isEnabled() is True
        assert rows[-1]._down.isEnabled() is False
        assert rows[-1]._up.isEnabled() is True
    finally:
        dialog.deleteLater()


def test_move_down_then_save_persists_exact_user_order(store, qapp) -> None:
    store.add_excel_password("first-value")
    store.add_excel_password("second-value")
    store.add_excel_password("third-value")
    dialog = ExcelPasswordManager(store)
    try:
        dialog._move_down(_rows(dialog)[0])
        dialog._on_save()
        assert dialog.saved is True
        values = [store.read_excel_password(i) for i in store.list_excel_passwords()]
        assert values == ["second-value", "first-value", "third-value"]
    finally:
        dialog.deleteLater()


# --- add and empty rows ----------------------------------------------------------

def test_add_password_gives_focus_to_new_field(store, qapp) -> None:
    dialog = ExcelPasswordManager(store)
    dialog.show()
    try:
        dialog._add_row()
        qapp.processEvents()  # the deferred focus request runs in the event loop, as it does after a real click
        new_row = _rows(dialog)[-1]
        assert new_row.edit.hasFocus() is True
    finally:
        dialog.deleteLater()


def test_empty_added_row_is_not_saved(store, qapp) -> None:
    dialog = ExcelPasswordManager(store)
    try:
        dialog._add_row()
        dialog._on_save()
        assert dialog.saved is False
        assert store.list_excel_passwords() == []
    finally:
        dialog.deleteLater()


# --- validation keeps the dialog open ----------------------------------------------

def test_duplicate_password_blocks_save_and_stays_open(store, qapp) -> None:
    store.add_excel_password("first-value")
    dialog = ExcelPasswordManager(store)
    try:
        dialog._add_row()
        dialog._rows[-1].edit.setText("first-value")
        dialog._on_save()
        assert dialog.saved is False
        message = dialog._rows[-1]._error.text()
        assert "matches" in message
        assert "first-value" not in message
        assert len(store.list_excel_passwords()) == 1
    finally:
        dialog.deleteLater()


def test_empty_password_error_is_shown_on_its_row(store, qapp) -> None:
    store.add_excel_password("first-value")
    dialog = ExcelPasswordManager(store)
    try:
        dialog._add_row()
        dialog._on_save()
        assert dialog.saved is False
        assert "cannot be empty" in dialog._rows[-1]._error.text()
    finally:
        dialog.deleteLater()


def test_valid_save_marks_dialog_saved(store, qapp) -> None:
    dialog = ExcelPasswordManager(store)
    try:
        dialog._add_row()
        dialog._rows[-1].edit.setText("new-value")
        dialog._on_save()
        assert dialog.saved is True
        assert len(store.list_excel_passwords()) == 1
    finally:
        dialog.deleteLater()


# --- cancel and Esc discard unsaved edits -----------------------------------------

def test_cancel_discards_edits_and_leaves_store_unchanged(store, qapp) -> None:
    store.add_excel_password("kept-value")
    before = store.list_excel_passwords()
    dialog = ExcelPasswordManager(store)
    dialog._add_row()
    dialog._rows[-1].edit.setText("discarded-value")
    dialog._rows[0].edit.setText("edited-value")
    dialog.cancel()
    dialog.deleteLater()
    assert store.list_excel_passwords() == before
    assert store.read_excel_password(before[0]) == "kept-value"


def test_escape_on_dirty_editor_shows_prompt_and_does_not_save_or_leave(store, qapp) -> None:
    store.add_excel_password("kept-value")
    dialog = ExcelPasswordManager(store)
    dialog.show()
    left: list[bool] = []
    dialog.leaveRequested.connect(lambda: left.append(True))
    dialog._add_row()
    dialog._rows[-1].edit.setText("escape-value")
    qapp.processEvents()
    QTest.keyClick(dialog._rows[0].edit, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert left == []
    assert dialog.saved is False
    assert not dialog._unsaved_bar.isHidden()
    assert len(store.list_excel_passwords()) == 1
    dialog.deleteLater()


def test_escape_on_clean_editor_leaves_without_saving(store, qapp) -> None:
    store.add_excel_password("kept-value")
    dialog = ExcelPasswordManager(store)
    dialog.show()
    left: list[bool] = []
    dialog.leaveRequested.connect(lambda: left.append(True))
    qapp.processEvents()
    QTest.keyClick(dialog._rows[0].edit, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert left == [True]
    assert dialog.saved is False
    dialog.deleteLater()


# --- removal confirmation ----------------------------------------------------

def test_declining_removal_keeps_saved_password(store, qapp) -> None:
    store.add_excel_password("confirm-value")
    dialog = ExcelPasswordManager(store)
    dialog.show()
    try:
        dialog._remove(_rows(dialog)[0])
        qapp.processEvents()
        assert dialog._remove_bar.isVisible() is True
        assert dialog._remove_text.text() == "Remove this saved Excel workbook password?"
        assert "confirm-value" not in dialog._remove_text.text()
        dialog._remove_keep.click()
        qapp.processEvents()
        assert dialog._remove_bar.isVisible() is False
        assert len(_rows(dialog)) == 1
        dialog._on_save()
        assert len(store.list_excel_passwords()) == 1
    finally:
        dialog.deleteLater()


def test_confirmed_removal_deletes_password_on_save(store, qapp) -> None:
    store.add_excel_password("delete-value")
    dialog = ExcelPasswordManager(store)
    try:
        dialog._remove(_rows(dialog)[0])
        dialog._remove_confirm.click()
        dialog._on_save()
        assert store.list_excel_passwords() == []
    finally:
        dialog.deleteLater()


def test_removal_confirmation_never_opens_a_message_box(store, qapp, monkeypatch) -> None:
    def fail(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("QMessageBox must not be used for removal")

    monkeypatch.setattr(QMessageBox, "question", fail)
    monkeypatch.setattr(QMessageBox, "exec", fail)
    store.add_excel_password("no-popup-value")
    dialog = ExcelPasswordManager(store)
    try:
        dialog._remove(_rows(dialog)[0])
        dialog._remove_keep.click()
        dialog._remove(_rows(dialog)[0])
        dialog._remove_confirm.click()
        assert len(_rows(dialog)) == 0
    finally:
        dialog.deleteLater()


# --- privacy card status and redaction -----------------------------------------------

def test_status_shows_counts_only() -> None:
    assert status_text(0) == "No passwords configured"
    assert status_text(1) == "1 password configured"
    assert status_text(3) == "3 passwords configured"


def test_privacy_status_refreshes_from_store(store, qapp) -> None:
    page = PrivacyPage(store)
    try:
        assert page._status.text() == "No passwords configured"
        store.add_excel_password("status-value")
        page.refresh_status()
        assert page._status.text() == "1 password configured"
        assert "status-value" not in page._status.text()
    finally:
        page.deleteLater()


def test_privacy_labels_never_contain_password_text(store, qapp) -> None:
    secret = "label-secret-marker"
    store.add_excel_password(secret)
    page = PrivacyPage(store)
    try:
        for label in page.findChildren(QLabel):
            assert secret not in label.text()
    finally:
        page.deleteLater()


def test_saved_confirmation_message_is_fixed_and_non_sensitive() -> None:
    assert manager_module.SAVED_MESSAGE == "Excel workbook passwords saved."

# --- keyboard -------------------------------------------------------------------

def test_ctrl_n_and_alt_a_add_rows(store, qapp) -> None:
    dialog = ExcelPasswordManager(store)
    dialog.show()
    dialog.activateWindow()
    qapp.processEvents()
    try:
        QTest.keyClick(dialog._add, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
        qapp.processEvents()
        assert len(_rows(dialog)) == 1
        QTest.keyClick(dialog._add, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
        qapp.processEvents()
        assert len(_rows(dialog)) == 2
    finally:
        dialog.deleteLater()


def test_delete_in_password_field_edits_text_and_keeps_row(store, qapp) -> None:
    store.add_excel_password("abcdef")
    dialog = ExcelPasswordManager(store)
    dialog.show()
    try:
        edit = _rows(dialog)[0].edit
        edit.setFocus()
        qapp.processEvents()
        edit.setCursorPosition(0)
        QTest.keyClick(edit, Qt.Key.Key_Delete)
        qapp.processEvents()
        assert len(_rows(dialog)) == 1
        assert edit.text() == "bcdef"
    finally:
        dialog.deleteLater()


def test_delete_on_row_action_removes_saved_row_after_confirmation(store, qapp) -> None:
    store.add_excel_password("keep-value")
    store.add_excel_password("drop-value")
    dialog = ExcelPasswordManager(store)
    dialog.show()
    try:
        action = _rows(dialog)[1]._remove
        action.setFocus()
        qapp.processEvents()
        QTest.keyClick(action, Qt.Key.Key_Delete)
        qapp.processEvents()
        assert dialog._remove_bar.isVisible() is True
        assert len(_rows(dialog)) == 2
        dialog._remove_confirm.click()
        qapp.processEvents()
        assert len(_rows(dialog)) == 1
    finally:
        dialog.deleteLater()
