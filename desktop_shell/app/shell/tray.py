"""System tray icon for keep-running mode: one icon with Open and Quit AutoHub actions."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app.theme.tokens import METRICS

TOOLTIP = "AutoHub"
NOTICE_TITLE = "AutoHub is still running"
NOTICE_TEXT = "AutoHub will continue running in the background. Click the tray icon to reopen it."


class TrayController(QObject):
    """Owns one QSystemTrayIcon and only emits intent. MainWindow decides what restore and exit mean."""

    restoreRequested = Signal()
    exitRequested = Signal()

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip(TOOLTIP)
        self._shown = False
        self._menu = QMenu()
        self._menu.setObjectName("trayMenu")
        self._menu.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open = QAction("Open", self._menu)
        self._open.triggered.connect(lambda _checked=False: self.restoreRequested.emit())
        self._exit = QAction("Quit AutoHub", self._menu)
        self._exit.triggered.connect(lambda _checked=False: self.exitRequested.emit())
        self._menu.addAction(self._open)
        self._menu.addSeparator()
        self._menu.addAction(self._exit)
        self._menu.aboutToShow.connect(self._fit_menu_width)
        self._fit_menu_width()
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    @staticmethod
    def is_available() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    @property
    def shown(self) -> bool:
        """The requested state. The native icon may still be hidden on a platform without tray support."""
        return self._shown

    @property
    def open_action(self) -> QAction:
        return self._open

    @property
    def exit_action(self) -> QAction:
        return self._exit

    @property
    def menu(self) -> QMenu:
        return self._menu

    def _fit_menu_width(self) -> None:
        """Uses the compact target width and widens only when the longest label needs more room."""
        self._menu.ensurePolished()
        fm = self._menu.fontMetrics()
        longest = max(fm.horizontalAdvance(action.text()) for action in (self._open, self._exit))
        frame = 2 * (METRICS.tray_menu_padding + 1)
        content = longest + 2 * METRICS.tray_menu_item_padding_x + frame
        self._menu.setMinimumWidth(max(METRICS.tray_menu_min_width, content))

    def show(self) -> None:
        self._shown = True
        if self.is_available():
            self._tray.show()

    def hide(self) -> None:
        self._shown = False
        self._tray.hide()

    def show_notice(self) -> None:
        if self.is_available() and QSystemTrayIcon.supportsMessages():
            self._tray.showMessage(NOTICE_TITLE, NOTICE_TEXT, self._tray.icon())

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restoreRequested.emit()
