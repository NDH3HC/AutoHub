"""Teams-style search field with a leading icon and a focus state."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLineEdit, QSizePolicy, QWidget

from app.shell.widgets import IconLabel, set_flag
from app.theme.tokens import METRICS


class SearchBox(QFrame):
    queryChanged = Signal(str)
    querySubmitted = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("searchBox")
        self.setFixedHeight(METRICS.search_height)
        self.setMinimumWidth(METRICS.search_min_width)
        self.setMaximumWidth(METRICS.search_max_width)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 6, 0)
        layout.setSpacing(8)

        icon = IconLabel("search", 14, self)
        icon.setObjectName("searchIcon")
        self._edit = QLineEdit(self)
        self._edit.setObjectName("searchInput")
        self._edit.setPlaceholderText("Search (Ctrl+E)")
        self._edit.setClearButtonEnabled(True)
        self._edit.textChanged.connect(self.queryChanged)
        self._edit.returnPressed.connect(self._submit)
        self._edit.installEventFilter(self)
        self._press_pos: QPoint | None = None
        self._active = False
        self._apply_active(False)

        layout.addWidget(icon)
        layout.addWidget(self._edit, 1)

    def text(self) -> str:
        return self._edit.text()

    @property
    def is_active(self) -> bool:
        return self._active

    def activate(self) -> None:
        self._activate()
        self._edit.selectAll()

    def deactivate(self) -> None:
        self._deactivate()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._edit:
            if event.type() == QEvent.Type.FocusOut:
                self._deactivate()
            elif isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Escape:
                self._deactivate()
                return True
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()
        if not self._active and event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press_pos is None:
            return
        if (event.position().toPoint() - self._press_pos).manhattanLength() < QApplication.startDragDistance():
            return
        self._press_pos = None
        handle = self.window().windowHandle()
        if handle is not None:
            handle.startSystemMove()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        event.accept()
        if self._press_pos is not None:
            self._press_pos = None
            self._activate()

    def _activate(self) -> None:
        if self._active:
            return
        self._apply_active(True)
        self._edit.setFocus(Qt.FocusReason.MouseFocusReason)

    def _deactivate(self) -> None:
        if not self._active:
            return
        self._apply_active(False)
        self._edit.clearFocus()

    def _apply_active(self, active: bool) -> None:
        self._active = active
        self._edit.setReadOnly(not active)
        self._edit.setFocusPolicy(Qt.FocusPolicy.StrongFocus if active else Qt.FocusPolicy.NoFocus)
        self._edit.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not active)
        if active:
            self.unsetCursor()
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        set_flag(self, "focused", active)

    def _submit(self) -> None:
        self.querySubmitted.emit(self._edit.text().strip())
