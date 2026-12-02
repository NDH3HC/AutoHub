"""Privacy page: PowerPoint password cards, rows, order, and store separation from Excel. Uses the real Qt widgets."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.core.security.credential_backends import PPTX_ORDER_KEY, QSettingsOrderStore
from app.core.security.credential_store import PPTX_TARGET_PREFIX, ExcelPasswordCredentialStore
from app.settings.privacy.excel_password_manager import ExcelPasswordManager
from app.settings.privacy.privacy_page import POWERPOINT_CARD_TEXT, PrivacyPage


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])

# --- Privacy --------------------------------------------------------------------------

class _MemBackend:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def write(self, target: str, secret: str) -> None:
        self.data[target] = secret

    def read(self, target: str) -> str | None:
        return self.data.get(target)

    def delete(self, target: str) -> None:
        self.data.pop(target, None)


class _Settings:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    def value(self, key, default=None):  # noqa: ANN001, ANN201
        return self.values.get(key, default)

    def setValue(self, key, value) -> None:  # noqa: ANN001
        self.values[key] = value


@pytest.fixture
def stores():
    backend = _MemBackend()
    settings = _Settings()
    excel = ExcelPasswordCredentialStore(backend, QSettingsOrderStore(settings))
    powerpoint = ExcelPasswordCredentialStore(
        backend,
        QSettingsOrderStore(settings, order_key=PPTX_ORDER_KEY),
        target_prefix=PPTX_TARGET_PREFIX,
    )
    return excel, powerpoint


def test_privacy_shows_excel_and_powerpoint_cards(qapp, stores) -> None:
    excel, powerpoint = stores
    page = PrivacyPage(excel, powerpoint_store=powerpoint)
    page.show()
    titles = [label.text() for label in page.findChildren(QLabel) if label.objectName() == "settingsCardTitle"]
    assert titles == ["Excel workbook passwords", "PowerPoint presentation passwords"]
    assert len([b for b in page.findChildren(QPushButton) if b.text() == "Manage passwords"]) == 2


def test_powerpoint_password_rows_have_all_controls(qapp, stores) -> None:
    _excel, powerpoint = stores
    powerpoint.add_excel_password("first-secret")
    powerpoint.add_excel_password("second-secret")
    dialog = ExcelPasswordManager(powerpoint, text=POWERPOINT_CARD_TEXT.manager)
    dialog.show()
    assert dialog._text.title == "PowerPoint presentation passwords"
    title = dialog.findChild(QLabel, "passwordDialogTitle")
    assert title is not None and title.text() == "PowerPoint presentation passwords"
    assert len(dialog._rows) == 2
    row = dialog._rows[0]
    names = {button.objectName() for button in row.findChildren(QPushButton) if button.objectName()}
    assert {"passwordReveal", "passwordMoveUp", "passwordMoveDown", "passwordRemove"} <= names
    assert row.edit.accessibleName() == "PowerPoint presentation password"


def test_powerpoint_and_excel_credentials_stay_separate(qapp, stores) -> None:
    excel, powerpoint = stores
    excel.add_excel_password("excel-only")
    powerpoint.add_excel_password("pptx-only")
    assert len(excel.list_excel_passwords()) == 1
    assert len(powerpoint.list_excel_passwords()) == 1
    assert excel.list_excel_passwords() != powerpoint.list_excel_passwords()


def test_powerpoint_order_persists_and_move_down_works(qapp, stores) -> None:
    _excel, powerpoint = stores
    first = powerpoint.add_excel_password("alpha-value")
    second = powerpoint.add_excel_password("bravo-value")
    powerpoint.reorder_excel_passwords([second, first])
    assert powerpoint.list_excel_passwords() == [second, first]
    dialog = ExcelPasswordManager(powerpoint, text=POWERPOINT_CARD_TEXT.manager)
    dialog.show()
    dialog._move_down(dialog._rows[0])
    dialog._on_save()
    assert powerpoint.list_excel_passwords() == [first, second]


def test_add_password_then_save_persists_in_powerpoint_store_only(qapp, stores) -> None:
    excel, powerpoint = stores
    dialog = ExcelPasswordManager(powerpoint, text=POWERPOINT_CARD_TEXT.manager)
    dialog.show()
    dialog._add_row()
    dialog._rows[-1].edit.setText("added-value-1")
    dialog._on_save()
    assert len(powerpoint.list_excel_passwords()) == 1
    assert excel.list_excel_passwords() == []
