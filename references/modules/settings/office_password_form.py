"""Administrator field for the password used to open protected Office files."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from autohub.core.administrator_store import AdministratorError, AdministratorStore
from autohub.core.dialogs import Dialogs
from autohub.core.password_dialog import SecretEdit
from autohub.ui.theme import set_muted

_TITLE = "Office file password"


class OfficePasswordForm(QWidget):
    """Saves the Office file password inside the encrypted Administrator settings."""

    def __init__(self, administrator: AdministratorStore, dialogs: Dialogs, parent: QWidget | None = None):
        super().__init__(parent)
        self._administrator = administrator
        self._dialogs = dialogs

        self._status = QLabel()
        set_muted(self._status, True)

        self._secret = SecretEdit("Enter a new password", "Office file password")
        self._field = self._secret.edit
        self._field.textChanged.connect(self._refresh)

        self._save_button = QPushButton("Save password")
        self._save_button.clicked.connect(self._on_save)
        self._clear_button = QPushButton("Clear password")
        self._clear_button.clicked.connect(self._on_clear)

        row = QHBoxLayout()
        row.addWidget(QLabel("Password:"))
        row.addWidget(self._secret, 1)
        row.addWidget(self._save_button)
        row.addWidget(self._clear_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._status)
        layout.addLayout(row)
        self._refresh()

    def refresh(self) -> None:
        """Re-read the state after the administrator store is locked or unlocked."""
        self._refresh()

    def _refresh(self, *_) -> None:
        if not self._administrator.unlocked:
            self._status.setText("Unlock the Administrator tab to view or change this password.")
            self._field.setEnabled(False)
            self._save_button.setEnabled(False)
            self._clear_button.setEnabled(False)
            return
        self._field.setEnabled(True)
        configured = bool(self._administrator.office_file_password())
        if configured:
            self._status.setText("Configured. Used first when AutoHub opens password-protected Office files.")
        else:
            self._status.setText("Not configured. Protected files use AutoHub's built-in passwords.")
        self._save_button.setEnabled(bool(self._field.text()))
        self._clear_button.setEnabled(configured)

    def _on_save(self) -> None:
        self._store(self._field.text(), "Could not save the password")
        self._field.clear()

    def _on_clear(self) -> None:
        if self._dialogs.confirm(_TITLE, "Remove the saved Office file password?"):
            self._store("", "Could not remove the password")

    def _store(self, password: str, failure: str) -> None:
        try:
            self._administrator.set_office_file_password(password)
        except AdministratorError as error:
            self._dialogs.error(_TITLE, f"{failure}:\n{error}")
        self._refresh()
