"""Frameless title bar with history controls, centered search, and window buttons."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from app.shell.search_box import SearchBox
from app.shell.widgets import IconButton, set_flag
from app.theme.tokens import METRICS


class TitleBar(QFrame):
    toggleAppBarRequested = Signal()
    backRequested = Signal()
    forwardRequested = Signal()
    minimizeRequested = Signal()
    maximizeRequested = Signal()
    closeRequested = Signal()
    searchChanged = Signal(str)
    searchSubmitted = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("titleBar")
        self.setFixedHeight(METRICS.title_bar_height)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(2)

        self._toggle = IconButton("sidebar", "Hide navigation", METRICS.history_icon_size, self)
        self._toggle.setObjectName("titleToggle")
        self._toggle.setFixedSize(METRICS.history_button_size, METRICS.history_button_size)
        self._toggle.clicked.connect(self.toggleAppBarRequested)
        layout.addWidget(self._toggle)
        layout.addStretch(1)

        self._back = self._history_button("back", "Back", self.backRequested)
        self._forward = self._history_button("forward", "Forward", self.forwardRequested)
        layout.addWidget(self._back)
        layout.addWidget(self._forward)
        layout.addSpacing(8)

        self.search_box = SearchBox(self)
        self.search_box.queryChanged.connect(self.searchChanged)
        self.search_box.querySubmitted.connect(self.searchSubmitted)
        layout.addWidget(self.search_box, 2)
        layout.addStretch(1)

        self._maximize = self._window_button("maximize", "Maximize", self.maximizeRequested, "windowControl")
        layout.addWidget(self._window_button("minimize", "Minimize", self.minimizeRequested, "windowControl"))
        layout.addWidget(self._maximize)
        layout.addWidget(self._window_button("close", "Close", self.closeRequested, "closeControl"))

    def set_history_state(self, can_go_back: bool, can_go_forward: bool) -> None:
        self._back.setEnabled(can_go_back)
        self._forward.setEnabled(can_go_forward)

    def set_maximized(self, maximized: bool) -> None:
        label = "Restore" if maximized else "Maximize"
        self._maximize.set_icon("restore" if maximized else "maximize")
        self._maximize.set_label(label)

    def set_app_bar_expanded(self, expanded: bool) -> None:
        self._toggle.set_label("Hide navigation" if expanded else "Show navigation")
        set_flag(self._toggle, "active", not expanded)

    def _history_button(self, icon: str, label: str, signal: Signal) -> IconButton:
        button = IconButton(icon, label, METRICS.history_icon_size, self)
        button.setObjectName("historyButton")
        button.setFixedSize(METRICS.history_button_size, METRICS.history_button_size)
        button.clicked.connect(signal)
        return button

    def _window_button(self, icon: str, label: str, signal: Signal, object_name: str) -> IconButton:
        button = IconButton(icon, label, METRICS.window_control_icon_size, self)
        button.setObjectName(object_name)
        button.setFixedSize(METRICS.title_control_width, METRICS.title_control_height)
        button.clicked.connect(signal)
        return button

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.maximizeRequested.emit()
        super().mouseDoubleClickEvent(event)
