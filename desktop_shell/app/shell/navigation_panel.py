"""Secondary navigation panel that lists the views of the active module."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from app.models import ModuleDefinition, NavigationEntry
from app.shell.widgets import IconButton, color_property, set_flag
from app.theme.icons import draw_icon
from app.theme.manager import ThemeManager
from app.theme.tokens import METRICS

_ICON_LEFT = 10.0
_ICON_TEXT_GAP = 10.0


class NavigationItem(IconButton):
    def __init__(self, entry: NavigationEntry, parent: QWidget | None = None) -> None:
        super().__init__(entry.icon, entry.label, METRICS.navigation_icon_size, parent)
        self.setObjectName("navigationItem")
        self.navigation_key = entry.key
        self.setFixedHeight(METRICS.navigation_item_height)
        self.setToolTip(entry.description or entry.label)

    def set_selected(self, selected: bool) -> None:
        set_flag(self, "selected", selected)

    def _paint_content(self, painter: QPainter) -> None:
        height = float(self.height())
        icon_size = float(self._icon_size)
        draw_icon(
            painter,
            QRectF(_ICON_LEFT, (height - icon_size) / 2, icon_size, icon_size),
            self._icon,
            self._icon_color,
        )
        text_left = _ICON_LEFT + icon_size + _ICON_TEXT_GAP
        painter.setPen(self._text_color)
        painter.drawText(
            QRectF(text_left, 0, self.width() - text_left - 8, height),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._label,
        )


class NavigationResizeHandle(QFrame):
    dragDelta = Signal(int)
    dragEnded = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navigationResizeHandle")
        self.setFixedWidth(METRICS.nav_resize_handle_width)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self._resizing = False
        self._drag_origin: int | None = None

    @property
    def is_resizing(self) -> bool:
        return self._resizing

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._resizing = True
            self._drag_origin = int(event.globalPosition().x())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._resizing or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        current = int(event.globalPosition().x())
        self.dragDelta.emit(current - self._drag_origin)
        self._drag_origin = current

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._resizing:
            self._resizing = False
            self._drag_origin = None
            self.dragEnded.emit()
        super().mouseReleaseEvent(event)


class CollapsedRail(QFrame):
    restoreRequested = Signal()
    dragDelta = Signal(int)
    gripColor = color_property("_grip_color")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navigationCollapsedRail")
        self.setFixedWidth(METRICS.nav_collapsed_rail_width)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setMouseTracking(True)
        self._over_grip = False
        self._grip_color = QColor(ThemeManager.tokens(ThemeManager.current()).icon_muted)
        self._press_x: int | None = None
        self._dragged = False
        self._tooltip = QLabel("Select or drag to expand")
        self._tooltip.setObjectName("navigationRailTooltip")
        self._tooltip.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self._tooltip.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._tooltip.hide()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QPen(self._grip_color, 2))
        center_x = self.width() / 2
        center_y = self.height() / 2
        for offset in (-3.0, 3.0):
            painter.drawLine(QPointF(center_x + offset, center_y - 8), QPointF(center_x + offset, center_y + 8))
        painter.end()

    def enterEvent(self, event: QEnterEvent) -> None:
        super().enterEvent(event)
        self._set_over_grip(self._grip_rect().contains(event.position().toPoint()))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._set_over_grip(self._grip_rect().contains(event.position().toPoint()))
        self._drag_move(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._set_over_grip(False)
        super().leaveEvent(event)

    def _grip_rect(self) -> QRectF:
        center_x = self.width() / 2
        center_y = self.height() / 2
        return QRectF(center_x - 8, center_y - 12, 16, 24)

    def _set_over_grip(self, over: bool) -> None:
        if over == self._over_grip:
            return
        self._over_grip = over
        self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.SizeHorCursor)
        if over:
            self._show_tooltip()
        else:
            self._tooltip.hide()

    def reset_press(self) -> None:
        self._press_x = None
        self._dragged = False

    def _show_tooltip(self) -> None:
        top_left = self.mapToGlobal(QPoint(self.width() + 6, self.height() // 2 - 12))
        self._tooltip.move(top_left)
        self._tooltip.adjustSize()
        self._tooltip.show()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_x = int(event.globalPosition().x())
            self._dragged = False
        super().mousePressEvent(event)

    def _drag_move(self, event: QMouseEvent) -> None:
        if self._press_x is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        current = int(event.globalPosition().x())
        if not self._dragged and abs(current - self._press_x) >= QApplication.startDragDistance():
            self._dragged = True
        if self._dragged:
            self.dragDelta.emit(current - self._press_x)
            self._press_x = current

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._press_x is not None and not self._dragged:
                self.restoreRequested.emit()
            self._press_x = None
            self._dragged = False
        super().mouseReleaseEvent(event)


class NavigationPanel(QFrame):
    navigationSelected = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navigationPanel")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self._module_key: str | None = None
        self._items: dict[str, NavigationItem] = {}
        self._group_labels: list[QLabel] = []
        self._open = True
        self._pending_collapse = QTimer(self)
        self._pending_collapse.setSingleShot(True)
        self._pending_collapse.setInterval(METRICS.nav_collapse_delay_ms)
        self._pending_collapse.timeout.connect(self._on_pending_collapse_timeout)
        self._below_min_requested = False
        self.setFixedWidth(METRICS.nav_default_width)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._body = QFrame(self)
        self._body.setObjectName("navigationBody")
        outer.addWidget(self._body, 1)
        self._handle = NavigationResizeHandle(self)
        self._handle.dragDelta.connect(self._on_drag_delta)
        self._handle.dragEnded.connect(self._cancel_pending_collapse)
        outer.addWidget(self._handle)
        self._rail = CollapsedRail(self)
        self._rail.restoreRequested.connect(self._restore_default)
        self._rail.dragDelta.connect(self._on_rail_drag)
        self._rail.hide()
        outer.addWidget(self._rail)

        self._layout = QVBoxLayout(self._body)
        self._layout.setContentsMargins(16, 20, 12, 12)
        self._layout.setSpacing(0)
        self._title = QLabel(self)
        self._title.setObjectName("navTitle")
        self._section = QLabel("Views", self)
        self._section.setObjectName("navSection")
        self._list = QVBoxLayout()
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(2)
        self._layout.addWidget(self._title)
        self._layout.addSpacing(16)
        self._layout.addWidget(self._section)
        self._layout.addSpacing(8)
        self._layout.addLayout(self._list)
        self._layout.addStretch(1)

    @property
    def module_key(self) -> str | None:
        return self._module_key

    def set_module(self, module: ModuleDefinition, selected_key: str) -> None:
        self._module_key = module.key
        self._title.setText(module.label)
        for item in self._items.values():
            self._list.removeWidget(item)
            item.setParent(None)
            item.deleteLater()
        for label in self._group_labels:
            self._list.removeWidget(label)
            label.setParent(None)
            label.deleteLater()
        self._items.clear()
        self._group_labels.clear()
        current_group = ""
        for entry in module.navigation:
            if entry.group and entry.group != current_group:
                current_group = entry.group
                header = QLabel(entry.group.upper(), self)
                header.setObjectName("navGroupLabel")
                self._list.addWidget(header)
                self._group_labels.append(header)
            item = NavigationItem(entry, self)
            item.clicked.connect(lambda _checked=False, key=entry.key: self.navigationSelected.emit(module.key, key))
            self._list.addWidget(item)
            self._items[entry.key] = item
        self.select_navigation(selected_key)

    def select_navigation(self, key: str) -> None:
        for nav_key, item in self._items.items():
            item.set_selected(nav_key == key)

    @property
    def is_open(self) -> bool:
        return self._open

    def set_open(self, open_: bool) -> None:
        if open_ == self._open:
            return
        self._open = open_
        self._rail.reset_press()
        self._body.setVisible(open_)
        self._handle.setVisible(open_)
        self._rail.setVisible(not open_)
        if open_:
            self.setFixedWidth(METRICS.nav_default_width)
        else:
            self.setFixedWidth(METRICS.nav_collapsed_rail_width)

    def toggle_open(self) -> None:
        self.set_open(not self._open)

    def _restore_default(self) -> None:
        self.set_open(True)

    def _on_rail_drag(self, delta: int) -> None:
        if self._open:
            return
        self.set_open(True)
        self._apply_width_within_limits(METRICS.nav_default_width + delta)

    def _apply_width_within_limits(self, width: int) -> None:
        self.setFixedWidth(max(METRICS.nav_min_width, min(width, METRICS.nav_max_width)))

    def _on_drag_delta(self, delta: int) -> None:
        if not self._open:
            return
        proposed = self.width() + delta
        if proposed >= METRICS.nav_min_width:
            self._cancel_pending_collapse()
            self.setFixedWidth(min(proposed, METRICS.nav_max_width))
        elif self.width() <= METRICS.nav_min_width:
            self._below_min_requested = delta < 0
            if self._below_min_requested and not self._pending_collapse.isActive():
                self._pending_collapse.start()
        else:
            self._cancel_pending_collapse()
            self.setFixedWidth(METRICS.nav_min_width)

    def _cancel_pending_collapse(self) -> None:
        self._pending_collapse.stop()
        self._below_min_requested = False

    def _on_pending_collapse_timeout(self) -> None:
        if not self._open or not self._below_min_requested or not self._handle.is_resizing:
            self._cancel_pending_collapse()
            return
        self._cancel_pending_collapse()
        self.set_open(False)
