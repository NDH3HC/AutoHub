"""Settings > Privacy page: one password card per Office kind. Status shows counts only, never values."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.settings.controls import SettingsCard, SettingsSeparator
from app.settings.privacy.excel_password_manager import (
    SAVED_MESSAGE,
    ExcelPasswordManager,
    PasswordManagerText,
)

CARD_TITLE = "Excel workbook passwords"
CARD_DESCRIPTION = "Manage passwords used to open protected Excel workbooks."
ACTION_TEXT = "Manage passwords"


@dataclass(frozen=True, slots=True)
class PasswordCardText:
    """The wording of one card. The defaults are the Excel card."""

    title: str = CARD_TITLE
    description: str = CARD_DESCRIPTION
    action: str = ACTION_TEXT
    manager: PasswordManagerText = PasswordManagerText()


POWERPOINT_CARD_TEXT = PasswordCardText(
    title="PowerPoint presentation passwords",
    description="Manage passwords used to open protected PowerPoint presentations.",
    action=ACTION_TEXT,
    manager=PasswordManagerText(
        title="PowerPoint presentation passwords",
        description="AutoHub tries these passwords in the order shown when a presentation requires a password.",
        saved_message="PowerPoint presentation passwords saved.",
        removal_question="Remove this saved PowerPoint presentation password?",
        field_name="PowerPoint presentation password",
    ),
)


def status_text(count: int) -> str:
    """Count only: no names, lengths, or values appear in the status line."""
    if count == 0:
        return "No passwords configured"
    if count == 1:
        return "1 password configured"
    return f"{count} passwords configured"


class PasswordCard(QWidget):
    """One password card: a status line and a Manage passwords action backed by one credential store."""

    def __init__(
        self,
        store: ExcelPasswordCredentialStore,
        text: PasswordCardText,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._text = text

        self._action = QPushButton(text.action, self)
        self._action.setObjectName("secondaryButton")
        self._action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action.setToolTip(text.action)
        self._action.clicked.connect(self.open_manager)

        self._card = SettingsCard(text.title, text.description, "lock", self._action, self)
        self._status = QLabel("", self._card)
        self._status.setObjectName("settingRowDescription")
        self._notice = QLabel("", self._card)
        self._notice.setObjectName("settingRowDescription")
        self._notice.hide()
        self._card.add_widget(self._status)
        self._card.add_widget(self._notice)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._card)
        self.refresh_status()

    def refresh_status(self) -> None:
        self._status.setText(status_text(len(self._store.list_excel_passwords())))

    def open_manager(self) -> None:
        dialog = ExcelPasswordManager(self._store, self, text=self._text.manager)
        dialog.exec()
        self.refresh_status()
        if dialog.saved:
            self._show_notice(self._text.manager.saved_message)

    def _show_notice(self, message: str) -> None:
        self._notice.setText(message)
        self._notice.show()


class PrivacyPage(QWidget):
    """Excel workbook card first; the PowerPoint card is added below it when a second store is supplied."""

    def __init__(
        self,
        store: ExcelPasswordCredentialStore,
        parent: QWidget | None = None,
        *,
        powerpoint_store: ExcelPasswordCredentialStore | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("privacyPage")
        self._store = store

        body = QWidget()
        body.setObjectName("settingsContent")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)

        title = QLabel("Privacy", body)
        title.setObjectName("settingsPageTitle")
        layout.addWidget(title)
        layout.addWidget(SettingsSeparator(body))

        self._excel_card = PasswordCard(store, PasswordCardText(), body)
        layout.addWidget(self._excel_card)

        self._powerpoint_card: PasswordCard | None = None
        if powerpoint_store is not None:
            self._powerpoint_card = PasswordCard(powerpoint_store, POWERPOINT_CARD_TEXT, body)
            layout.addWidget(self._powerpoint_card)
        layout.addStretch(1)

        scroll = QScrollArea(self)
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    @property
    def _status(self) -> QLabel:
        """The Excel card's status line; kept under its original name for the Privacy tests."""
        return self._excel_card._status

    def refresh_status(self) -> None:
        self._excel_card.refresh_status()
        if self._powerpoint_card is not None:
            self._powerpoint_card.refresh_status()

    def open_manager(self) -> None:
        self._excel_card.open_manager()
