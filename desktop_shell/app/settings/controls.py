"""Reusable Settings controls: toggle switch, theme selector, cards, and rows."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QRadioButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from app.core.content_open import ContentOpenMode
from app.settings.store import THEME_DARK, THEME_LIGHT, THEME_SYSTEM
from app.shell.widgets import IconLabel, set_flag
from app.theme.manager import ThemeManager


class ToggleSwitch(QFrame):
    toggled = Signal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("toggleSwitch")
        self.setFixedSize(40, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._checked = checked
        set_flag(self, "checked", checked)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool) -> None:
        if checked == self._checked:
            return
        self._checked = checked
        set_flag(self, "checked", checked)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.setChecked(not self._checked)
            self.toggled.emit(self._checked)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        track_color = tokens.accent if self._checked else tokens.toggle_off
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(track_color))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        knob = 14.0
        x = self.width() - knob - 3 if self._checked else 3.0
        painter.setBrush(QColor(tokens.toggle_thumb))
        painter.drawEllipse(QRectF(x, (self.height() - knob) / 2, knob, knob))
        painter.end()


class ThemeOptionDelegate(QStyledItemDelegate):
    """Paints a left check on the current theme and a neutral hover row."""

    _ROW_HEIGHT = 32
    _CHECK_WIDTH = 28

    def __init__(self, current: Callable[[], str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current = current

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(option.rect.width(), self._ROW_HEIGHT)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(4, 2, -4, -2)
        if option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.hover_bg))
            painter.drawRoundedRect(rect, 4, 4)
        selected = index.data(Qt.ItemDataRole.UserRole) == self._current()
        if selected:
            pen = QPen(QColor(tokens.accent), 1.6)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            check_rect = QRectF(option.rect.left() + 12, option.rect.center().y() - 4, 9, 8)
            painter.drawPolyline(
                [check_rect.topLeft() + QPointF(0, 4), check_rect.topLeft() + QPointF(3, 7), check_rect.topLeft() + QPointF(9, 0)]
            )
        painter.setPen(QColor(tokens.text_primary))
        text_rect = QRect(option.rect.left() + self._CHECK_WIDTH, option.rect.top(), option.rect.width() - self._CHECK_WIDTH - 12, option.rect.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(index.data(Qt.ItemDataRole.DisplayRole)))
        painter.restore()


class ThemeSelector(QComboBox):
    themeChanged = Signal(str)

    _OPTIONS = (
        (THEME_SYSTEM, "Follow operating system theme"),
        (THEME_LIGHT, "Light"),
        (THEME_DARK, "Dark"),
    )

    def __init__(self, current: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("themeSelector")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(230)
        self.setFixedHeight(30)
        for key, label in self._OPTIONS:
            self.addItem(label, key)
        self._set_current(current)
        self._popup = QListView(self)
        self._popup.setObjectName("themeSelectorPopup")
        self._popup.setItemDelegate(ThemeOptionDelegate(self.current, self._popup))
        self._popup.setMouseTracking(True)
        self._popup.setCursor(Qt.CursorShape.PointingHandCursor)
        self._popup.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setView(self._popup)
        self.activated.connect(self._on_activated)

    def current(self) -> str:
        return str(self.currentData())

    def _set_current(self, theme: str) -> None:
        index = self.findData(theme)
        if index >= 0:
            self.setCurrentIndex(index)

    def _on_activated(self, index: int) -> None:
        self.themeChanged.emit(str(self.itemData(index)))

    def _select(self, theme: str) -> None:
        self._set_current(theme)
        self.themeChanged.emit(theme)


class ContentOpenSelector(QFrame):
    """Two mutually exclusive option cards; each card wraps one radio button and emits only on user clicks."""

    modeChanged = Signal(object)

    _OPTIONS = (
        (ContentOpenMode.MAIN_WINDOW, "Main window"),
        (ContentOpenMode.NEW_WINDOW, "New window"),
    )

    def __init__(self, current: ContentOpenMode, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("contentOpenSelector")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._cards: dict[ContentOpenMode, QFrame] = {}
        self._buttons: dict[ContentOpenMode, QRadioButton] = {}
        for mode, label in self._OPTIONS:
            card = QFrame(self)
            card.setObjectName("contentOpenCard")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(12, 8, 16, 8)
            button = QRadioButton(label, card)
            button.setObjectName("contentOpenRadio")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, chosen=mode: self._select(chosen))
            self._group.addButton(button)
            card_layout.addWidget(button)
            row.addWidget(card)
            self._cards[mode] = card
            self._buttons[mode] = button
        row.addStretch(1)
        self.set_mode(current)

    def mode(self) -> ContentOpenMode:
        for mode, button in self._buttons.items():
            if button.isChecked():
                return mode
        return ContentOpenMode.MAIN_WINDOW

    def set_mode(self, mode: ContentOpenMode) -> None:
        """Programmatic update; does not emit `modeChanged`."""
        self._buttons[mode].setChecked(True)
        current = self.mode()
        for option, card in self._cards.items():
            set_flag(card, "selected", option is current)

    def _select(self, mode: ContentOpenMode) -> None:
        self.set_mode(mode)
        self.modeChanged.emit(mode)


class SettingRow(QFrame):
    def __init__(self, title: str, description: str, control: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 10)
        layout.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(2)
        heading = QLabel(title, self)
        heading.setObjectName("settingRowTitle")
        text.addWidget(heading)
        if description:
            detail = QLabel(description, self)
            detail.setObjectName("settingRowDescription")
            detail.setWordWrap(True)
            text.addWidget(detail)
        layout.addLayout(text, 1)
        self._state: QLabel | None = None
        if isinstance(control, ToggleSwitch):
            self._state = QLabel("Off", self)
            self._state.setObjectName("settingStateLabel")
            self._state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            control.toggled.connect(lambda checked: self._state.setText("On" if checked else "Off"))
            self._state.setText("On" if control.isChecked() else "Off")
            layout.addWidget(self._state, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(control, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


class SettingsSeparator(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsSeparator")
        self.setFixedHeight(1)


class SettingsCard(QFrame):
    def __init__(
        self,
        title: str,
        description: str = "",
        icon: str = "",
        header_control: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("settingsCard")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(20, 16, 20, 16)
        self._layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(12)
        if icon:
            header.addWidget(IconLabel(icon, 20, self), 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        heading = QLabel(title, self)
        heading.setObjectName("settingsCardTitle")
        titles.addWidget(heading)
        if description:
            detail = QLabel(description, self)
            detail.setObjectName("settingsCardDescription")
            detail.setWordWrap(True)
            titles.addWidget(detail)
        header.addLayout(titles, 1)
        if header_control is not None:
            header.addWidget(header_control, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._layout.addLayout(header)

    def add_widget(self, widget: QWidget) -> None:
        self._layout.addWidget(widget)

    def add_row(self, row: SettingRow) -> None:
        self._layout.addWidget(row)
