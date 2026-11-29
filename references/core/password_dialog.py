"""Masked password prompt that stays open until the verifier accepts the password or the user cancels."""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from autohub.core.administrator_store import AdministratorError


class SecretEdit(QWidget):
    """Masked text field with an optional Show checkbox."""

    def __init__(self, placeholder: str = "", accessible_name: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.Password)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setAccessibleName(accessible_name)
        self.show_box = QCheckBox("Show")
        self.show_box.setAccessibleName(f"Show {accessible_name}".strip())
        self.show_box.toggled.connect(self._set_visible)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.show_box)

    def text(self) -> str:
        return self.edit.text()

    def _set_visible(self, shown: bool) -> None:
        self.edit.setEchoMode(QLineEdit.Normal if shown else QLineEdit.Password)


class PasswordDialog(QDialog):
    def __init__(self, title: str, verify: Callable[[str], bool], parent: QWidget | None = None):
        super().__init__(parent)
        self._verify = verify
        self.setWindowTitle(title)
        self.setModal(True)

        self._secret = SecretEdit("Administrator password", "Password")
        self._password = self._secret.edit

        self._error = QLabel("Incorrect password")
        self._error.setStyleSheet("color: #c42b1c;")
        self._error.setAccessibleName("Password error")
        self._error.hide()

        self._buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self._buttons.button(QDialogButtonBox.Ok).setDefault(True)
        self._buttons.accepted.connect(self._submit)
        self._buttons.rejected.connect(self.reject)

        form = QFormLayout()
        form.addRow("Password:", self._secret)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Enter the administrator password to open this tab."))
        layout.addLayout(form)
        layout.addWidget(self._error)
        layout.addWidget(self._buttons)
        self._password.setFocus()

    def _submit(self) -> None:
        try:
            accepted = self._verify(self._password.text())
        except AdministratorError as error:
            self._show_error(str(error))
            return
        if accepted:
            self.accept()
            return
        self._show_error("Incorrect password")

    def _show_error(self, text: str) -> None:
        self._error.setText(text)
        self._error.show()
        self._password.clear()
        self._password.setFocus()
