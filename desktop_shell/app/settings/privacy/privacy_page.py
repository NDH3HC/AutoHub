"""Settings > Privacy page: one password card per Office kind. Status shows counts only, never values."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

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
        page_title="Manage presentation passwords",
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

    manageRequested = Signal(object)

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

    @property
    def store(self) -> ExcelPasswordCredentialStore:
        return self._store

    @property
    def card_text(self) -> PasswordCardText:
        return self._text

    def open_manager(self) -> None:
        """Ask the Privacy page to show the editor in place. No dialog or window is created here."""
        self.manageRequested.emit(self)

    def show_notice(self, message: str) -> None:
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
        self._overview = scroll
        self._child_host = QWidget(self)
        self._child_host.setObjectName("privacyManagerHost")
        self._child_layout = QVBoxLayout(self._child_host)
        self._child_layout.setContentsMargins(0, 0, 0, 0)
        self._stack = QStackedWidget(self)
        self._stack.setObjectName("privacyStack")
        self._stack.addWidget(scroll)
        self._stack.addWidget(self._child_host)
        self._manager: ExcelPasswordManager | None = None
        self._manager_card: PasswordCard | None = None
        self._excel_card.manageRequested.connect(self._open_manager)
        if self._powerpoint_card is not None:
            self._powerpoint_card.manageRequested.connect(self._open_manager)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._stack)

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

    def open_target(self, target: str) -> None:
        """Open a card's editor from Settings search. `target` is "excel", "powerpoint", or "" for the overview.

        A dirty editor blocks the switch and keeps its edits; the in-page prompt is shown instead.
        """
        card = self._card_for(target)
        if target and card is None:
            return
        if self._manager is not None:
            if card is not None and self._manager_card is card:
                return
            if not self._manager.request_leave():
                return
        if card is not None:
            self._open_manager(card)

    def prepare_leave(self) -> bool:
        """Called by Settings before switching sections. False when the editor has unsaved changes."""
        if self._manager is None:
            return True
        return self._manager.request_leave()

    def hideEvent(self, event: QEvent) -> None:  # noqa: N802
        # A clean editor drops its state when the page is hidden; a dirty one keeps its prompt until the user decides.
        if self._manager is not None and not self._manager.is_dirty():
            self._close_manager()
        super().hideEvent(event)

    def _card_for(self, target: str) -> PasswordCard | None:
        if target == "excel":
            return self._excel_card
        if target == "powerpoint":
            return self._powerpoint_card
        return None

    def _open_manager(self, card: PasswordCard) -> None:
        """Show the editor in the Privacy content area; the sidebar and Settings window stay as they are."""
        if self._manager is not None:
            return
        manager = ExcelPasswordManager(card.store, self._child_host, text=card.card_text.manager)
        manager.leaveRequested.connect(self._close_manager)
        self._manager = manager
        self._manager_card = card
        self._child_layout.addWidget(manager)
        self._stack.setCurrentWidget(self._child_host)

    def _close_manager(self) -> None:
        """Return to the Privacy overview and drop the editor's plaintext draft."""
        manager, card = self._manager, self._manager_card
        if manager is None or card is None:
            return
        saved = manager.saved
        manager.clear_secrets()
        self._child_layout.removeWidget(manager)
        manager.hide()
        manager.deleteLater()
        self._manager = None
        self._manager_card = None
        self._stack.setCurrentWidget(self._overview)
        self.refresh_status()
        if saved:
            card.show_notice(card.card_text.manager.saved_message)
