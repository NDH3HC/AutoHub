"""Icon widgets whose colors are driven by QSS qproperty rules."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Property, QRectF, Qt
from PySide6.QtGui import QColor, QPaintEvent, QPainter
from PySide6.QtWidgets import QPushButton, QWidget

from app.theme.icons import draw_icon
from app.theme.manager import ThemeManager


def color_property(attribute: str) -> Any:
    def getter(self: Any) -> QColor:
        return getattr(self, attribute)

    def setter(self: Any, value: QColor) -> None:
        setattr(self, attribute, value)
        self.update()

    return Property(QColor, getter, setter)


def set_flag(widget: QWidget, name: str, value: bool) -> None:
    widget.setProperty(name, "true" if value else "false")
    for target in (widget, *widget.findChildren(QWidget)):
        target.style().unpolish(target)
        target.style().polish(target)


class IconLabel(QWidget):
    iconColor = color_property("_icon_color")

    def __init__(self, icon: str, size: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon = icon
        self._icon_color = QColor(ThemeManager.tokens(ThemeManager.current()).icon)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        draw_icon(painter, QRectF(self.rect()), self._icon, self._icon_color)
        painter.end()


class IconButton(QPushButton):
    iconColor = color_property("_icon_color")
    textColor = color_property("_text_color")
    indicatorColor = color_property("_indicator_color")

    def __init__(self, icon: str, label: str, icon_size: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon = icon
        self._icon_size = icon_size
        tokens = ThemeManager.tokens(ThemeManager.current())
        self._icon_color = QColor(tokens.icon)
        self._text_color = QColor(tokens.text_primary)
        self._indicator_color = QColor(0, 0, 0, 0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_label(label)

    def set_label(self, label: str) -> None:
        self.setToolTip(label)
        self.setAccessibleName(label)
        self._label = label
        self.update()

    def set_icon(self, icon: str) -> None:
        self._icon = icon
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        self._paint_content(painter)
        painter.end()

    def _paint_content(self, painter: QPainter) -> None:
        size = float(self._icon_size)
        rect = QRectF((self.width() - size) / 2, (self.height() - size) / 2, size, size)
        draw_icon(painter, rect, self._icon, self._icon_color)
