"""Frameless title bar with history controls, centered search, and window buttons."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QImage, QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from app.identity.view_model import AccountView
from app.shell.account_widgets import AccountButton, AccountFlyout
from app.shell.more_menu import PIN_SHORTCUT, MoreMenu
from app.shell.search_box import SearchBox
from app.shell.widgets import IconButton, set_flag
from app.theme.tokens import METRICS


class TitleBar(QFrame):
    toggleAppBarRequested = Signal()
    backRequested = Signal()
    forwardRequested = Signal()
    settingsRequested = Signal()
    minimizeRequested = Signal()
    maximizeRequested = Signal()
    closeRequested = Signal()
    searchChanged = Signal(str)
    searchSubmitted = Signal(str)
    unpinRequested = Signal()
    viewAccountRequested = Signal()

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

        self._more = IconButton("more", "More options", METRICS.history_icon_size, self)
        self._more.setObjectName("moreButton")
        self._more.setFixedSize(METRICS.title_action_size, METRICS.title_action_size)
        self._more.clicked.connect(self._open_more_menu)
        self._more_menu = MoreMenu(self)
        self._more_menu.settingsRequested.connect(self.settingsRequested)

        # Shown only while always-on-top is on. Hidden with setVisible, never recreated.
        self._pin_button = IconButton("pin", "Unpin window", METRICS.history_icon_size, self)
        self._pin_button.setObjectName("pinButton")
        self._pin_button.setFixedSize(METRICS.title_action_size, METRICS.title_action_size)
        # set_label also sets the tooltip, so the shortcut hint is applied afterwards.
        self._pin_button.setToolTip(f"Unpin window ({PIN_SHORTCUT})")
        self._pin_button.clicked.connect(self.unpinRequested)
        self._pin_button.setVisible(False)
        layout.addWidget(self._pin_button)
        layout.addWidget(self._more)

        # Account sits after More and before the window controls, so More's position does not change.
        self._account = AccountButton(self)
        self._account.clicked.connect(self._toggle_account_flyout)
        self._account_flyout = AccountFlyout(self)
        self._account_flyout.viewAccountRequested.connect(self.viewAccountRequested)
        self._account_flyout.closed.connect(self._on_account_closed)
        layout.addWidget(self._account)

        self._maximize = self._window_button("maximize", "Maximize", self.maximizeRequested, "windowControl")
        layout.addWidget(self._window_button("minimize", "Minimize", self.minimizeRequested, "windowControl"))
        layout.addWidget(self._maximize)
        layout.addWidget(self._window_button("close", "Close", self.closeRequested, "closeControl"))

    def set_history_state(self, can_go_back: bool, can_go_forward: bool) -> None:
        self._back.setEnabled(can_go_back)
        self._forward.setEnabled(can_go_forward)

    def pin_action(self) -> QAction:
        return self._more_menu.pin_action()

    def settings_action(self) -> QAction:
        return self._more_menu.settings_action()

    def set_pinned(self, pinned: bool) -> None:
        """View-only update driven by MainWindow.alwaysOnTopChanged; holds no state of its own."""
        self._more_menu.set_pin_checked(pinned)
        self._pin_button.setVisible(pinned)

    def set_maximized(self, maximized: bool) -> None:
        label = "Restore" if maximized else "Maximize"
        self._maximize.set_icon("restore" if maximized else "maximize")
        self._maximize.set_label(label)

    def set_app_bar_expanded(self, expanded: bool) -> None:
        self._toggle.set_label("Hide navigation" if expanded else "Show navigation")
        set_flag(self._toggle, "active", not expanded)

    def set_account_view(self, view: AccountView) -> None:
        """View-only update from the account controller; the title bar keeps no identity state."""
        self._account_flyout.set_view(view)

    def set_account_avatar(self, image: QImage | None) -> None:
        self._account.set_avatar(image)
        self._account_flyout.set_avatar(image)

    def account_flyout_visible(self) -> bool:
        return self._account_flyout.isVisible()

    def _open_more_menu(self) -> None:
        self._account_flyout.close()
        self._more_menu.open_below(self._more)

    def _toggle_account_flyout(self) -> None:
        if self._account_flyout.isVisible():
            self._account_flyout.close()
            return
        self._more_menu.hide()
        self._account.set_open(True)
        self._account_flyout.show_attached(self, self.window())

    def _on_account_closed(self) -> None:
        self._account.set_open(False)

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
