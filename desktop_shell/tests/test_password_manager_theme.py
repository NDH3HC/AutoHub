"""Theme and layout checks for the shared password manager dialog in Light and Dark themes.

Uses an in-memory credential store and dummy values only, so no real credentials are touched or printed.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.settings.privacy.excel_password_manager import ExcelPasswordManager
from app.theme.manager import ThemeManager
from app.theme.tokens import DARK_TOKENS, LIGHT_TOKENS


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


@pytest.fixture(params=[LIGHT_TOKENS, DARK_TOKENS], ids=["light", "dark"])
def themed(qapp: QApplication, request):  # noqa: ANN001, ANN201
    ThemeManager.apply(qapp, request.param.name)
    yield request.param
    ThemeManager.apply(qapp, DARK_TOKENS.name)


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


@pytest.fixture
def store() -> ExcelPasswordCredentialStore:
    s = ExcelPasswordCredentialStore(_MemoryBackend(), _MemoryOrder())
    s.add_excel_password("dummy-first")
    s.add_excel_password("dummy-second")
    return s


def _shown(dialog: ExcelPasswordManager, qapp: QApplication) -> ExcelPasswordManager:
    dialog.show()
    qapp.processEvents()
    return dialog


def test_dialog_surface_follows_active_theme(store, qapp, themed) -> None:
    dialog = _shown(ExcelPasswordManager(store), qapp)
    try:
        image = dialog.grab().toImage()
        sample = image.pixelColor(4, image.height() - 4).name()
        assert sample == themed.card_bg.lower()
    finally:
        dialog.close()
        dialog.deleteLater()


def test_title_and_description_use_readable_text_colours(store, qapp, themed) -> None:
    dialog = _shown(ExcelPasswordManager(store), qapp)
    try:
        title = dialog.findChild(QLabel, "passwordDialogTitle")
        description = dialog.findChild(QLabel, "passwordDialogDescription")
        assert title is not None and title.text() == dialog._text.title
        assert description is not None and description.text() == dialog._text.description
        sheet = qapp.styleSheet()
        assert f"QLabel#passwordDialogTitle {{ color: {themed.text_primary};" in sheet
        assert f"QLabel#passwordDialogDescription {{ color: {themed.text_secondary};" in sheet
    finally:
        dialog.close()
        dialog.deleteLater()


def test_enabled_and_disabled_move_arrows_are_visually_distinct(store, qapp, themed) -> None:
    dialog = _shown(ExcelPasswordManager(store), qapp)
    try:
        first, last = dialog._rows[0], dialog._rows[-1]
        assert first._up.isEnabled() is False
        assert first._up.iconColor.name() == themed.icon_disabled.lower()
        assert first._down.isEnabled() is True
        assert first._down.iconColor.name() == themed.icon.lower()
        assert last._down.isEnabled() is False
        assert last._down.iconColor.name() == themed.icon_disabled.lower()
        assert first._down.iconColor != first._up.iconColor
    finally:
        dialog.close()
        dialog.deleteLater()


def test_minimum_width_fits_password_row_controls(store, qapp, themed) -> None:
    dialog = _shown(ExcelPasswordManager(store), qapp)
    try:
        assert 560 <= dialog.minimumWidth() <= 620
        assert dialog.width() >= dialog.minimumWidth()
        row = dialog._rows[0]
        assert row.width() >= row.sizeHint().width()
        for button in (row._reveal, row._up, row._down, row._remove):
            assert button.isVisible()
            assert button.geometry().right() < row.width()
        assert row.edit.width() > 0
    finally:
        dialog.close()
        dialog.deleteLater()


def test_two_rows_do_not_overlap_and_stay_in_order(store, qapp, themed) -> None:
    dialog = _shown(ExcelPasswordManager(store), qapp)
    try:
        first, second = dialog._rows
        assert first.geometry().bottom() < second.geometry().top()
        assert first.edit.geometry().right() < first._reveal.geometry().left()
        assert second.edit.geometry().right() < second._reveal.geometry().left()
    finally:
        dialog.close()
        dialog.deleteLater()


def test_action_controls_use_pointing_hand_cursor(store, qapp, themed) -> None:
    dialog = _shown(ExcelPasswordManager(store), qapp)
    try:
        row = dialog._rows[0]
        for widget in (row._reveal, row._up, row._down, row._remove, dialog._add, dialog._cancel, dialog._save):
            assert widget.cursor().shape() == Qt.CursorShape.PointingHandCursor
    finally:
        dialog.close()
        dialog.deleteLater()


def test_secondary_actions_have_readable_text(store, qapp, themed) -> None:
    dialog = _shown(ExcelPasswordManager(store), qapp)
    try:
        sheet = qapp.styleSheet()
        assert isinstance(dialog._add, QPushButton) and isinstance(dialog._cancel, QPushButton)
        assert f"QPushButton#secondaryButton {{ background: transparent; color: {themed.text_primary};" in sheet
        assert f"QPushButton#passwordRemove {{ background: transparent; color: {themed.text_primary};" in sheet
    finally:
        dialog.close()
        dialog.deleteLater()
