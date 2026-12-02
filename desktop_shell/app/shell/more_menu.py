"""Top-bar overflow menu: a lightweight popup anchored to the More button."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QWidget

from app.theme.icons import draw_icon
from app.theme.manager import ThemeManager
from app.theme.tokens import METRICS

_ICON_PX = 16
_MENU_MIN_WIDTH = 270  # compact target; the content's size hint widens the menu when needed
_MENU_ANCHOR_GAP = METRICS.app_bar_item_gap  # visual gap between the More button and the menu
PIN_SHORTCUT = "Ctrl+Shift+T"
SETTINGS_SHORTCUT = "Ctrl+,"


def anchored_menu_position(button: QRect, menu: QSize, available: QRect, gap: int) -> QPoint:
    """Top-left for a menu opened from a button, in logical coordinates.

    The menu's centre aligns with the button's centre, is kept inside `available`,
    sits `gap` px below the button, and flips above the button when there is no room below.
    """
    centred = button.center().x() - menu.width() // 2
    max_x = available.right() + 1 - menu.width()
    x = min(max(centred, available.left()), max_x)

    below = button.bottom() + 1 + gap
    if below + menu.height() <= available.bottom() + 1:
        y = below
    else:
        y = button.top() - gap - menu.height()
    y = max(y, available.top())
    return QPoint(x, y)


def _themed_icon(name: str, color_name: str) -> QIcon:
    color = QColor(color_name)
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
        self._pin.toggled.connect(self._refresh_icons)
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
        """Opens the menu from the anchor's global geometry; the position is final before `popup()`."""
        self.ensurePolished()
        size = self.sizeHint().expandedTo(self.minimumSize())
        top_left = anchor.mapToGlobal(QPoint(0, 0))
        button = QRect(top_left, QSize(anchor.width(), anchor.height()))
        available = anchor.screen().availableGeometry()
        self.popup(anchored_menu_position(button, size, available, _MENU_ANCHOR_GAP))

    def _refresh_icons(self, _checked: bool = False) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        # The pin glyph takes the accent colour while pinned; the menu item keeps its checked state.
        pin_color = tokens.accent if self._pin.isChecked() else tokens.icon
        self._pin.setIcon(_themed_icon("pin", pin_color))
        self._settings.setIcon(_themed_icon("settings", tokens.icon))

    def _on_pin(self, _checked: bool = False) -> None:
        self.hide()

    def _on_settings(self, _checked: bool = False) -> None:
        self.hide()
        self.settingsRequested.emit()
