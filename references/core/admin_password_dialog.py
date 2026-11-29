"""Dialog to set a new Administrator password, optionally after confirming the current one."""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from autohub.core.administrator_store import MIN_PASSWORD_LENGTH, AdministratorError, generate_password
from autohub.core.password_dialog import SecretEdit


class AdminPasswordDialog(QDialog):
    """Collects (current, new) administrator passwords. `verify_current` is None on first-run setup."""

    def __init__(
        self,
        title: str,
        verify_current: Callable[[str], bool] | None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._verify_current = verify_current
        self.setWindowTitle(title)
        self.setModal(True)

        self._current = SecretEdit("Current administrator password", "Current password") if verify_current else None
        self._new = SecretEdit(f"At least {MIN_PASSWORD_LENGTH} characters", "New password")
        self._confirm = SecretEdit("Repeat the new password", "Confirm new password")

        self._error = QLabel()
        self._error.setStyleSheet("color: #c42b1c;")
        self._error.setAccessibleName("Password error")
        self._error.hide()

        generate = QPushButton("Generate random password")
        generate.setAccessibleName("Generate random password")
        generate.clicked.connect(self._on_generate)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setDefault(True)
        buttons.accepted.connect(self._submit)
        buttons.rejected.connect(self.reject)

        form = QFormLayout()
        if self._current is not None:
            form.addRow("Current password:", self._current)
        form.addRow("New password:", self._new)
        form.addRow("Confirm:", self._confirm)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "The administrator password cannot be recovered. A generated password is shown only in this dialog; "
            "write it down before you continue."
        ))
        layout.addLayout(form)
        layout.addWidget(generate)
        layout.addWidget(self._error)
        layout.addWidget(buttons)

    def passwords(self) -> tuple[str, str]:
        """(current, new). Current is empty on first-run setup."""
        return (self._current.text() if self._current is not None else ""), self._new.text()

    def _on_generate(self) -> None:
        password = generate_password()
        for field in (self._new, self._confirm):
            field.edit.setText(password)
            field.show_box.setChecked(True)
        self._error.hide()

    def _submit(self) -> None:
        if self._current is not None:
            try:
                current_ok = self._verify_current(self._current.text())
            except AdministratorError as error:
                self._fail(str(error))
                return
            if not current_ok:
                self._fail("The current administrator password is incorrect.", clear=self._current)
                return
        if len(self._new.text()) < MIN_PASSWORD_LENGTH:
            self._fail(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
            return
        if self._new.text() != self._confirm.text():
            self._fail("The new passwords do not match.")
            return
        self.accept()

    def _fail(self, text: str, clear: SecretEdit | None = None) -> None:
        self._error.setText(text)
        self._error.show()
        if clear is not None:
            clear.edit.clear()
            clear.edit.setFocus()
