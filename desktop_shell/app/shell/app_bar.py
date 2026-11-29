"""Narrow module switcher with icon, label, and accent indicator."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from app.models import ModuleDefinition
from app.shell.widgets import IconButton, set_flag
from app.theme.icons import draw_icon
from app.theme.tokens import METRICS


class AppBarItem(IconButton):
    def __init__(self, module: ModuleDefinition, parent: QWidget | None = None) -> None:
        super().__init__(module.icon, module.label, METRICS.app_bar_icon_size, parent)
        self.setObjectName("appBarItem")
        self._show_name = False
        self.setFixedHeight(METRICS.app_bar_item_height)
        self.setFixedWidth(METRICS.app_bar_width)

    def set_selected(self, selected: bool) -> None:
        set_flag(self, "selected", selected)

    def set_show_name(self, show: bool) -> None:
        self._show_name = show
        self._icon_size = METRICS.app_bar_icon_size_with_label if show else METRICS.app_bar_icon_size
        self.setFixedHeight(METRICS.app_bar_item_height_with_label if show else METRICS.app_bar_item_height)
        self.update()

    def _paint_label(self, painter: QPainter, width: float, top: float, height: float) -> None:
        font = QFont(METRICS.font_family)
        font.setPixelSize(METRICS.app_bar_label_font_px)
        painter.setFont(font)
        painter.setPen(self._text_color)
        padding = float(METRICS.app_bar_horizontal_padding)
        available = width - 2 * padding
        text = QFontMetrics(font).elidedText(self._label, Qt.TextElideMode.ElideRight, int(available))
        painter.drawText(
            QRectF(padding, top, available, height),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            text,
        )

    def _paint_content(self, painter: QPainter) -> None:
        painter.setClipRect(QRectF(self.rect()))
        width = float(self.width())
        height = float(self.height())
        icon_size = float(self._icon_size)
        spacing = float(METRICS.app_bar_icon_label_spacing)
        label_height = float(METRICS.app_bar_label_height)
        block_height = icon_size + spacing + label_height if self._show_name else icon_size
        top = (height - block_height) / 2
        draw_icon(
            painter,
            QRectF((width - icon_size) / 2, top, icon_size, icon_size),
            self._icon,
            self._icon_color,
        )
        if self._show_name:
            self._paint_label(painter, width, top + icon_size + spacing, label_height)
        if self._indicator_color.alpha() > 0:
            bar_height = float(METRICS.app_bar_indicator_height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._indicator_color)
            painter.drawRoundedRect(
                QRectF(0, (height - bar_height) / 2, METRICS.app_bar_indicator_width, bar_height),
                1.5,
                1.5,
            )


class AppBar(QFrame):
    moduleSelected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("appBar")
        self.setFixedWidth(METRICS.app_bar_width)
        self._items: dict[str, AppBarItem] = {}
        self._expanded = True
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 8, 0, 8)
        self._layout.setSpacing(METRICS.app_bar_item_gap)
        self._layout.addStretch(1)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(METRICS.app_bar_animation_ms)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._apply_width)
        self._animation.finished.connect(self._on_animation_finished)

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool, animate: bool = True) -> None:
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self._animation.stop()
        if expanded:
            self.setVisible(True)
        target = METRICS.app_bar_width if expanded else 0
        if animate:
            self._animation.setStartValue(self.width())
            self._animation.setEndValue(target)
            self._animation.start()
        else:
            self._apply_width(target)
            self._on_animation_finished()

    def _apply_width(self, width: int) -> None:
        self.setFixedWidth(int(width))

    def _on_animation_finished(self) -> None:
        if not self._expanded:
            self.setVisible(False)

    def add_module(self, module: ModuleDefinition) -> None:
        if module.key in self._items:
            raise ValueError(f"App bar already contains module '{module.key}'.")
        item = AppBarItem(module, self)
        item.clicked.connect(lambda _checked=False, key=module.key: self.moduleSelected.emit(key))
        self._layout.insertWidget(len(self._items), item, 0, Qt.AlignmentFlag.AlignHCenter)
        self._items[module.key] = item

    def select_module(self, key: str) -> None:
        for module_key, item in self._items.items():
            item.set_selected(module_key == key)

    def set_show_names(self, show: bool) -> None:
        for item in self._items.values():
            item.set_show_name(show)

    def has_module(self, key: str) -> bool:
        return key in self._items

    def module_keys(self) -> tuple[str, ...]:
        return tuple(self._items)

    def set_shortcut_hints(self, hints: dict[str, str]) -> None:
        for key, item in self._items.items():
            item.setToolTip(hints.get(key, item.toolTip()))
