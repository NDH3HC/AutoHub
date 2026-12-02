"""Top-bar overflow menu: a lightweight popup anchored to the More button."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QWidget

from app.theme.icons import draw_icon
from app.theme.manager import ThemeManager

_ICON_PX = 16
_MENU_MIN_WIDTH = 300
PIN_SHORTCUT = "Ctrl+Shift+T"
SETTINGS_SHORTCUT = "Ctrl+,"


def _themed_icon(name: str) -> QIcon:
    color = QColor(ThemeManager.tokens(ThemeManager.current()).icon)
    pixmap = QPixmap(_ICON_PX, _ICON_PX)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    draw_icon(painter, QRectF(0, 0, _ICON_PX, _ICON_PX), name, color)
    painter.end()
    return QIcon(pixmap)


class MoreMenu(QMenu):
    """Owns the More actions. The window adds them to itself so their shortcuts work while the menu is closed."""

    settingsRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("moreMenu")
        self.setMinimumWidth(_MENU_MIN_WIDTH)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # An outside press only closes the menu; the anchor button does not receive that click.
        self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay, True)
        self._pin = QAction("Pin window on top", self)
        self._pin.setCheckable(True)
        self._pin.setShortcut(QKeySequence(PIN_SHORTCUT))
        self._pin.triggered.connect(self._on_pin)
        self.addAction(self._pin)
        self._settings = QAction("Settings", self)
        self._settings.setShortcut(QKeySequence(SETTINGS_SHORTCUT))
        self._settings.triggered.connect(self._on_settings)
        self.addAction(self._settings)
        self.aboutToShow.connect(self._refresh_icons)
        self._refresh_icons()

    def pin_action(self) -> QAction:
        return self._pin

    def settings_action(self) -> QAction:
        return self._settings

    def set_pin_checked(self, checked: bool) -> None:
        """Mirrors the window state; the window remains the source of truth."""
        self._pin.setChecked(checked)

    def open_below(self, anchor: QWidget) -> None:
        """Right-aligns the menu under the anchor; Qt keeps the popup on screen."""
        corner = anchor.mapToGlobal(QPoint(anchor.width(), anchor.height()))
        self.popup(QPoint(corner.x() - self.sizeHint().width(), corner.y()))

    def _refresh_icons(self) -> None:
        self._settings.setIcon(_themed_icon("settings"))

    def _on_pin(self, _checked: bool = False) -> None:
        self.hide()

    def _on_settings(self, _checked: bool = False) -> None:
        self.hide()
        self.settingsRequested.emit()
