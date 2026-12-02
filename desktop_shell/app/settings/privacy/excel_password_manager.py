"""In-page password manager for protected Office files. Edits a draft; writes to the store only on Save.

The editor is a plain widget placed in the Settings > Privacy content area. It never opens a dialog or window.
"""

from __future__ import annotations

import hmac
import json
import os
from dataclasses import dataclass

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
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

INDEX_WIDTH = 22
ROW_SPACING = 6
PASSWORD_GUTTER = INDEX_WIDTH + ROW_SPACING
PASSWORD_FIELD_MIN_WIDTH = 200
PASSWORD_FIELD_MAX_WIDTH = 560
REMOVE_WIDTH = 96
PASSWORD_CONTENT_MAX_WIDTH = 880


@dataclass(frozen=True, slots=True)
class PasswordManagerText:
    """User-visible strings for one password manager. The defaults are the Excel wording."""

    title: str = TITLE
    description: str = DESCRIPTION
    saved_message: str = SAVED_MESSAGE
    removal_question: str = "Remove this saved Excel workbook password?"
    field_name: str = "Excel workbook password"
    page_title: str = "Manage workbook passwords"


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
        self._index_label.setFixedWidth(INDEX_WIDTH)
        self._index_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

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
        self._remove.setFixedWidth(REMOVE_WIDTH)
        self._remove.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._remove.setObjectName("passwordRemove")
        self._remove.setToolTip("Remove password")
        self._remove.setAccessibleName("Remove password")
        self._remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove.clicked.connect(lambda: self.removeRequested.emit(self))

        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.edit.setMinimumWidth(PASSWORD_FIELD_MIN_WIDTH)
        self.edit.setMaximumWidth(PASSWORD_FIELD_MAX_WIDTH)
        top = QHBoxLayout()
        top.setSpacing(ROW_SPACING)
        top.setAlignment(Qt.AlignmentFlag.AlignVCenter)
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


class ExcelPasswordManager(QWidget):
    """Ordered, masked, in-page editor. Cancel and Back discard the draft; nothing is written until Save succeeds.

    Emits `leaveRequested` when the page should close and the Privacy overview should return.
    """

    leaveRequested = Signal()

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
        self._store = store
        self._rows: list[PasswordRow] = []
        # Saved rows keep only their credential IDs; the editors hold the text, so the page has no second plaintext copy.
        loaded = load_draft(store)
        self._ids: list[str | None] = [row.credential_id for row in loaded]
        # Keyed digest of the saved texts for dirty checks; the saved plaintext itself is not kept.
        self._digest_key = os.urandom(32)
        self._baseline = self._digest([row.text for row in loaded])
        self.saved = False

        self._crumb_link = QPushButton("Privacy", self)
        self._crumb_link.setObjectName("breadcrumbLink")
        self._crumb_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self._crumb_link.setToolTip("Back to Privacy")
        self._crumb_link.setAccessibleName("Back to Privacy")
        self._crumb_link.clicked.connect(self.request_leave)
        chevron = QLabel(">", self)
        chevron.setObjectName("breadcrumbChevron")
        current = QLabel(self._text.page_title, self)
        current.setObjectName("breadcrumbCurrent")
        crumbs = QHBoxLayout()
        crumbs.setSpacing(8)
        crumbs.addWidget(self._crumb_link)
        crumbs.addWidget(chevron)
        crumbs.addWidget(current)
        crumbs.addStretch(1)

        title = QLabel(self._text.title, self)
        title.setObjectName("passwordDialogTitle")
        description = QLabel(self._text.description, self)
        description.setObjectName("passwordDialogDescription")
        description.setWordWrap(True)
        self._notice = QLabel("", self)
        self._notice.setObjectName("passwordNotice")
        self._notice.hide()

        self._list = QVBoxLayout()
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(10)
        body = QWidget()
        body.setObjectName("passwordList")
        body.setLayout(self._list)
        body.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("passwordScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(body)
        # Keeps the list at its content height so the actions follow it; long lists scroll inside this area.
        self._scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._empty = QLabel("No passwords configured.", self)
        self._empty.setObjectName("cardDescription")

        self._add = QPushButton("+ Add password", self)
        self._add.setObjectName("secondaryButton")
        self._add.setToolTip("Add password")
        self._add.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add.clicked.connect(self._add_row)
        # Page-scoped shortcuts: active only while focus is inside this editor, never app-wide.
        self._add_shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        self._add_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._add_shortcut.activated.connect(self._add_row)
        self._add_alt_shortcut = QShortcut(QKeySequence("Alt+A"), self)
        self._add_alt_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._add_alt_shortcut.activated.connect(self._add_row)
        self._delete_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        self._delete_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._delete_shortcut.activated.connect(self._delete_focused_row)
        self._cancel = QPushButton("Cancel", self)
        self._cancel.setObjectName("secondaryButton")
        self._cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel.clicked.connect(self.cancel)
        self._save = QPushButton("Save", self)
        self._save.setObjectName("primaryButton")
        self._save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save.clicked.connect(self._on_save)

        self._unsaved_bar = QFrame(self)
        self._unsaved_bar.setObjectName("unsavedBar")
        bar_text = QLabel("You have unsaved changes.", self._unsaved_bar)
        bar_text.setObjectName("unsavedBarText")
        self._prompt_save = QPushButton("Save", self._unsaved_bar)
        self._prompt_save.setObjectName("primaryButton")
        self._prompt_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prompt_save.clicked.connect(self._on_save)
        self._prompt_discard = QPushButton("Discard", self._unsaved_bar)
        self._prompt_discard.setObjectName("secondaryButton")
        self._prompt_discard.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prompt_discard.clicked.connect(self.cancel)
        self._prompt_cancel = QPushButton("Cancel", self._unsaved_bar)
        self._prompt_cancel.setObjectName("secondaryButton")
        self._prompt_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prompt_cancel.clicked.connect(self._hide_unsaved_prompt)
        bar = QHBoxLayout(self._unsaved_bar)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.addWidget(bar_text, 1)
        bar.addWidget(self._prompt_save)
        bar.addWidget(self._prompt_discard)
        bar.addWidget(self._prompt_cancel)
        self._unsaved_bar.hide()

        self._pending_remove: PasswordRow | None = None
        self._remove_bar = QFrame(self)
        self._remove_bar.setObjectName("unsavedBar")
        self._remove_text = QLabel("", self._remove_bar)
        self._remove_text.setObjectName("unsavedBarText")
        self._remove_confirm = QPushButton("Remove", self._remove_bar)
        self._remove_confirm.setObjectName("primaryButton")
        self._remove_confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_confirm.clicked.connect(self._confirm_remove)
        self._remove_keep = QPushButton("Keep", self._remove_bar)
        self._remove_keep.setObjectName("secondaryButton")
        self._remove_keep.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_keep.clicked.connect(self._keep_row)
        remove_bar = QHBoxLayout(self._remove_bar)
        remove_bar.setContentsMargins(12, 8, 12, 8)
        remove_bar.addWidget(self._remove_text, 1)
        remove_bar.addWidget(self._remove_confirm)
        remove_bar.addWidget(self._remove_keep)
        self._remove_bar.hide()

        add_row = QHBoxLayout()
        add_row.addSpacing(PASSWORD_GUTTER)
        add_row.addWidget(self._add)
        add_row.addStretch(1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(self._cancel)
        actions.addWidget(self._save)

        column = QWidget(self)
        column.setObjectName("passwordColumn")
        column.setMaximumWidth(PASSWORD_CONTENT_MAX_WIDTH)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addLayout(crumbs)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addSpacing(8)
        layout.addWidget(self._empty)
        layout.addWidget(self._scroll)
        layout.addWidget(self._remove_bar)
        layout.addLayout(add_row)
        layout.addWidget(self._notice)
        layout.addWidget(self._unsaved_bar)
        layout.addSpacing(8)
        layout.addLayout(actions)
        layout.addStretch(1)

        page = QHBoxLayout(self)
        page.setContentsMargins(32, 28, 32, 28)
        page.addWidget(column, 1, Qt.AlignmentFlag.AlignLeft)

        for row in loaded:
            self._append_row(row.text)
        loaded.clear()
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
        self._append_row("")
        self._ids.append(None)
        self._refresh()
        # Focus after the event loop lays out the new row; an earlier request is overridden by window activation.
        QTimer.singleShot(0, self, self._focus_last_row)

    def _focus_last_row(self) -> None:
        if self._rows:
            self._rows[-1].focus_edit()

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
        self._ids[a], self._ids[b] = self._ids[b], self._ids[a]
        for widget in self._rows:
            self._list.removeWidget(widget)
        for widget in self._rows:
            self._list.addWidget(widget)
        self._refresh()

    def _remove(self, row: PasswordRow) -> None:
        index = self._rows.index(row)
        if self._ids[index] is not None:
            # Saved rows are confirmed in place; the password value is never shown in the prompt.
            self._pending_remove = row
            self._remove_text.setText(self._text.removal_question)
            self._remove_bar.show()
            self._remove_keep.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self._drop_row(row)

    def _confirm_remove(self) -> None:
        row, self._pending_remove = self._pending_remove, None
        self._remove_bar.hide()
        if row is not None and row in self._rows:
            self._drop_row(row)

    def _keep_row(self) -> None:
        self._pending_remove = None
        self._remove_bar.hide()

    def _drop_row(self, row: PasswordRow) -> None:
        index = self._rows.index(row)
        self._rows.pop(index)
        self._ids.pop(index)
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
        draft = [DraftRow(self._ids[i], text) for i, text in enumerate(texts)]
        try:
            commit_draft(self._store, draft)
        except CredentialStoreError:
            self._show_notice("Passwords could not be saved. Check Windows Credential Manager and try again.", error=True)
            return
        self.saved = True
        self._hide_unsaved_prompt()
        self._keep_row()
        self._reset_reveal()
        self.leaveRequested.emit()

    def _show_notice(self, message: str, *, error: bool) -> None:
        self._notice.setText(message)
        self._notice.setProperty("error", error)
        self._notice.show()

    # --- leaving the page: Cancel, breadcrumb/Back, and the unsaved-changes prompt ---

    def _digest(self, texts: list[str]) -> bytes:
        return hmac.digest(self._digest_key, json.dumps(texts).encode("utf-8"), "sha256")

    def is_dirty(self) -> bool:
        """True when the editors differ from the saved list in text, count, or order."""
        return self._digest([row.edit.text() for row in self._rows]) != self._baseline

    def request_leave(self) -> bool:
        """The single leave path for Back, the breadcrumb, Escape, and Settings navigation.

        An active removal confirmation is cancelled first and nothing else happens. A dirty draft shows the
        in-page Save, Discard, or Cancel prompt. Otherwise the editor emits `leaveRequested`. Returns True when
        the page may close now.
        """
        if self._pending_remove is not None:
            self._keep_row()
            return False
        if self.is_dirty():
            self._unsaved_bar.show()
            self._prompt_save.setFocus(Qt.FocusReason.OtherFocusReason)
            return False
        self.leaveRequested.emit()
        return True

    def event(self, event: QEvent) -> bool:
        # Claim Escape from window-level shortcuts (such as search exit) so it reaches keyPressEvent here.
        if event.type() == QEvent.Type.ShortcutOverride and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key.Key_Escape:
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.request_leave()
            event.accept()
            return
        super().keyPressEvent(event)

    def cancel(self) -> None:
        """Discard every temporary edit and leave the page. Nothing is written to the store."""
        self._reset_reveal()
        self._hide_unsaved_prompt()
        self._keep_row()
        self.leaveRequested.emit()

    def _hide_unsaved_prompt(self) -> None:
        self._unsaved_bar.hide()

    def clear_secrets(self) -> None:
        """Drop plaintext from the editors and clear every other reference to row state.

        The page calls this before deleting the widget.
        """
        for row in self._rows:
            row.edit.clear()
        self._rows.clear()
        self._ids.clear()
        self._baseline = b""
        self._keep_row()
