"""Modal password manager for protected Excel workbooks. Edits a draft; writes to the store only on Save."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.security.credential_store import CredentialStoreError, ExcelPasswordCredentialStore
from app.settings.privacy.password_draft import DraftRow, commit_draft, load_draft
from app.shell.widgets import IconButton
from app.theme.manager import ThemeManager
from app.settings.privacy.password_rules import (
    can_move_down,
    can_move_up,
    validate_draft,
)

TITLE = "Excel workbook passwords"
DESCRIPTION = "AutoHub tries these passwords in the order shown when a workbook requires a password."
SAVED_MESSAGE = "Excel workbook passwords saved."


@dataclass(frozen=True, slots=True)
class PasswordManagerText:
    """User-visible strings for one password manager. The defaults are the Excel wording."""

    title: str = TITLE
    description: str = DESCRIPTION
    saved_message: str = SAVED_MESSAGE
    removal_question: str = "Remove this saved Excel workbook password?"
    field_name: str = "Excel workbook password"


class _PasswordIconButton(IconButton):
    """Icon button that picks its glyph color from the active theme on every paint, so state always wins over QSS polish."""

    def _paint_content(self, painter: QPainter) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        if not self.isEnabled():
            color = tokens.icon_disabled
        elif self.isChecked() or self.isDown():
            color = tokens.accent
        elif self.underMouse():
            color = tokens.text_primary
        else:
            color = tokens.icon
        self._icon_color = QColor(color)
        super()._paint_content(painter)


class PasswordRow(QWidget):
    """One masked password row. Its text is never placed in a label, tooltip, or accessible description."""

    moveUpRequested = Signal(object)
    moveDownRequested = Signal(object)
    removeRequested = Signal(object)
    revealChanged = Signal(object)

    def __init__(self, text: str, parent: QWidget | None = None, *, field_name: str = "Excel workbook password") -> None:
        super().__init__(parent)
        self.setObjectName("passwordRow")
        self._index_label = QLabel("", self)
        self._index_label.setObjectName("passwordIndex")

        self.edit = QLineEdit(text, self)
        self.edit.setObjectName("passwordEdit")
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setAccessibleName(field_name)
        self.edit.setPlaceholderText("Password")

        self._error = QLabel("", self)
        self._error.setObjectName("passwordError")
        self._error.hide()

        self._reveal = self._icon_button("eye", "Show password", "passwordReveal", self)
        self._reveal.setCheckable(True)
        self._reveal.toggled.connect(self._on_reveal)
        self._up = self._icon_button("arrow_up", "Move up", "passwordMoveUp", self)
        self._up.clicked.connect(lambda: self.moveUpRequested.emit(self))
        self._down = self._icon_button("arrow_down", "Move down", "passwordMoveDown", self)
        self._down.clicked.connect(lambda: self.moveDownRequested.emit(self))
        self._remove = QPushButton("Remove", self)
        self._remove.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._remove.setObjectName("passwordRemove")
        self._remove.setToolTip("Remove password")
        self._remove.setAccessibleName("Remove password")
        self._remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove.clicked.connect(lambda: self.removeRequested.emit(self))

        self.edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self._index_label)
        top.addWidget(self.edit, 1)
        top.addWidget(self._reveal)
        top.addWidget(self._up)
        top.addWidget(self._down)
        top.addWidget(self._remove)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(top)
        layout.addWidget(self._error)

    def _icon_button(self, icon: str, tooltip: str, name: str, parent: QWidget) -> _PasswordIconButton:
        button = _PasswordIconButton(icon, tooltip, 16, parent)
        button.setObjectName(name)
        button.setFixedSize(28, 28)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return button

    def set_position(self, position: int, count: int) -> None:
        self._index_label.setText(f"{position + 1}.")
        self._up.setEnabled(can_move_up(position))
        self._down.setEnabled(can_move_down(position, count))

    def set_error(self, message: str) -> None:
        self._error.setText(message)
        self._error.setVisible(bool(message))

    def set_revealed(self, revealed: bool) -> None:
        self._reveal.setChecked(revealed)

    def focus_edit(self) -> None:
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def is_revealed(self) -> bool:
        return self._reveal.isChecked()

    def _on_reveal(self, checked: bool) -> None:
        self.edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)
        self._reveal.setToolTip("Hide password" if checked else "Show password")
        self._reveal.setAccessibleName(self._reveal.toolTip())
        self.revealChanged.emit(self)


class ExcelPasswordManager(QDialog):
    """Ordered, masked editor. Cancel and Esc discard the draft; nothing is written until Save succeeds."""

    def __init__(
        self,
        store: ExcelPasswordCredentialStore,
        parent: QWidget | None = None,
        *,
        text: PasswordManagerText | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("excelPasswordManager")
        self._text = text or PasswordManagerText()
        self.setWindowTitle(self._text.title)
        self.setModal(True)
        self.setMinimumWidth(600)
        self._store = store
        self._rows: list[PasswordRow] = []
        self._draft: list[DraftRow] = load_draft(store)
        self.saved = False

        title = QLabel(self._text.title, self)
        title.setObjectName("passwordDialogTitle")
        description = QLabel(self._text.description, self)
        description.setObjectName("passwordDialogDescription")
        description.setWordWrap(True)
        self._notice = QLabel("", self)
        self._notice.setObjectName("passwordNotice")
        self._notice.hide()

        self._list = QVBoxLayout()
        self._list.setSpacing(8)
        body = QWidget()
        body.setObjectName("passwordList")
        body.setLayout(self._list)
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("passwordScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(body)
        self._empty = QLabel("No passwords configured.", self)
        self._empty.setObjectName("cardDescription")

        self._add = QPushButton("+ Add password", self)
        self._add.setObjectName("secondaryButton")
        self._add.setToolTip("Add password")
        self._add.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add.clicked.connect(self._add_row)
        # Dialog-scoped shortcuts only; they never reach the AutoHub window shortcuts.
        self._add_shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        self._add_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._add_shortcut.activated.connect(self._add_row)
        self._add_alt_shortcut = QShortcut(QKeySequence("Alt+A"), self)
        self._add_alt_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._add_alt_shortcut.activated.connect(self._add_row)
        self._delete_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        self._delete_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._delete_shortcut.activated.connect(self._delete_focused_row)
        self._cancel = QPushButton("Cancel", self)
        self._cancel.setObjectName("secondaryButton")
        self._cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel.clicked.connect(self.reject)
        self._save = QPushButton("Save", self)
        self._save.setObjectName("primaryButton")
        self._save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save.clicked.connect(self._on_save)

        footer = QHBoxLayout()
        footer.addWidget(self._add)
        footer.addStretch(1)
        footer.addWidget(self._cancel)
        footer.addWidget(self._save)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addWidget(self._empty)
        layout.addWidget(self._scroll, 1)
        layout.addWidget(self._notice)
        layout.addLayout(footer)

        for row in self._draft:
            self._append_row(row.text)
        self._refresh()

    # --- draft editing --------------------------------------------------------

    def _append_row(self, text: str) -> PasswordRow:
        row = PasswordRow(text, self, field_name=self._text.field_name)
        row.moveUpRequested.connect(self._move_up)
        row.moveDownRequested.connect(self._move_down)
        row.removeRequested.connect(self._remove)
        row.revealChanged.connect(self._on_reveal_changed)
        self._rows.append(row)
        self._list.addWidget(row)
        return row

    def _add_row(self) -> None:
        row = self._append_row("")
        self._refresh()
        # Focus after the event loop lays out the new row; an earlier request is overridden by window activation.
        QTimer.singleShot(0, row.focus_edit)

    def _move_up(self, row: PasswordRow) -> None:
        index = self._rows.index(row)
        if can_move_up(index):
            self._swap(index, index - 1)

    def _move_down(self, row: PasswordRow) -> None:
        index = self._rows.index(row)
        if can_move_down(index, len(self._rows)):
            self._swap(index, index + 1)

    def _swap(self, a: int, b: int) -> None:
        self._rows[a], self._rows[b] = self._rows[b], self._rows[a]
        self._draft[a], self._draft[b] = self._draft[b], self._draft[a]
        for widget in self._rows:
            self._list.removeWidget(widget)
        for widget in self._rows:
            self._list.addWidget(widget)
        self._refresh()

    def _remove(self, row: PasswordRow) -> None:
        index = self._rows.index(row)
        if self._draft[index].credential_id is not None:
            # Deleting a saved password is confirmed; the password value is never shown in the prompt.
            if not self._confirm(self._text.removal_question):
                return
        self._rows.pop(index)
        self._draft.pop(index)
        self._list.removeWidget(row)
        row.deleteLater()
        self._refresh()

    def _delete_focused_row(self) -> None:
        # Delete while typing in a password field edits text; it removes a row only from a row action button.
        focus = QApplication.focusWidget()
        if isinstance(focus, QLineEdit):
            return
        for row in self._rows:
            if focus is not None and row.isAncestorOf(focus):
                self._remove(row)
                return

    def _on_reveal_changed(self, row: PasswordRow) -> None:
        if row.is_revealed():
            self.reveal_only(row)

    def _confirm(self, question: str) -> bool:
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.question(self, TITLE, question, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def _refresh(self) -> None:
        count = len(self._rows)
        for position, row in enumerate(self._rows):
            row.set_position(position, count)
        self._empty.setVisible(count == 0)
        self._scroll.setVisible(count > 0)

    # --- reveal: one row at a time, reset when the dialog closes --------------

    def reveal_only(self, shown: PasswordRow | None) -> None:
        for row in self._rows:
            if row is not shown:
                row.set_revealed(False)

    def _reset_reveal(self) -> None:
        for row in self._rows:
            row.set_revealed(False)

    # --- save and cancel --------------------------------------------------------

    def _on_save(self) -> None:
        texts = [row.edit.text() for row in self._rows]
        errors = validate_draft(texts)
        for row in self._rows:
            row.set_error("")
        if errors:
            for error in errors:
                self._rows[error.row].set_error(error.message)
            self._rows[errors[0].row].focus_edit()
            self._show_notice("Fix the highlighted passwords to save.", error=True)
            return
        draft = [DraftRow(self._draft[i].credential_id if i < len(self._draft) else None, text) for i, text in enumerate(texts)]
        try:
            commit_draft(self._store, draft)
        except CredentialStoreError:
            self._show_notice("Passwords could not be saved. Check Windows Credential Manager and try again.", error=True)
            return
        self.saved = True
        self._reset_reveal()
        self.accept()

    def _show_notice(self, message: str, *, error: bool) -> None:
        self._notice.setText(message)
        self._notice.setProperty("error", error)
        self._notice.show()

    def reject(self) -> None:
        self._reset_reveal()
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: ANN001
        self._reset_reveal()
        super().closeEvent(event)
