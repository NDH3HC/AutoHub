"""Settings module pages: a sidebar, a page host, and the Appearance page."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from app.settings.controls import SettingRow, SettingsCard, SettingsSeparator, ThemeSelector, ToggleSwitch
from app.settings.store import SettingsStore
from app.shell.widgets import set_flag
from app.theme.icons import draw_icon
from app.theme.manager import ThemeManager


class SettingsSidebarItem(QFrame):
    """Compact left-aligned navigation row with an icon, hover, and purple selection."""

    clicked = Signal()

    def __init__(self, label: str, icon: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsSidebarItem")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(32)
        self._label = label
        self._icon = icon
        self._selected = False
        self._hovered = False

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        set_flag(self, "selected", selected)
        self.update()

    def matches(self, query: str) -> bool:
        return not query or query in self._label.lower()

    def enterEvent(self, event: QEnterEvent) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(4, 1, -4, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        if self._selected:
            painter.setBrush(QColor(tokens.selected_bg))
            painter.drawRoundedRect(rect, 6, 6)
            painter.setBrush(QColor(tokens.accent))
            painter.drawRoundedRect(QRectF(rect.left(), rect.top() + 7, 3, rect.height() - 14), 1.5, 1.5)
        elif self._hovered:
            painter.setBrush(QColor(tokens.hover_bg))
            painter.drawRoundedRect(rect, 6, 6)
        icon_color = QColor(tokens.accent if self._selected else tokens.icon_muted)
        draw_icon(painter, QRectF(14, (self.height() - 16) / 2, 16, 16), self._icon, icon_color)
        painter.setPen(QColor(tokens.text_primary if self._selected else tokens.text_secondary))
        painter.drawText(
            QRectF(40, 0, self.width() - 48, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._label,
        )
        painter.end()


class SettingsSidebar(QFrame):
    sectionSelected = Signal(str)

    def __init__(self, selected: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsSidebar")
        self.setFixedWidth(280)
        self._items: dict[str, SettingsSidebarItem] = {}
        self._selected = selected
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 24, 16, 16)
        layout.setSpacing(4)

        header = QLabel("Settings", self)
        header.setObjectName("settingsSidebarHeader")
        layout.addWidget(header)
        layout.addSpacing(12)

        search = QLineEdit(self)
        search.setObjectName("settingsSearch")
        search.setPlaceholderText("Find in Settings (Ctrl+F)")
        search.setClearButtonEnabled(True)
        search.textChanged.connect(self._filter)
        self._search = search
        layout.addWidget(search)
        layout.addSpacing(12)

        self._items_layout = QVBoxLayout()
        self._items_layout.setSpacing(4)
        layout.addLayout(self._items_layout)
        layout.addStretch(1)

    def add_item(self, key: str, title: str, icon: str) -> None:
        if key in self._items:
            raise ValueError(f"Settings page '{key}' is already registered.")
        item = SettingsSidebarItem(title, icon, self)
        item.clicked.connect(lambda key=key: self.select(key))
        item.set_selected(key == self._selected)
        self._items_layout.addWidget(item)
        self._items[key] = item

    def select(self, key: str) -> None:
        self._selected = key
        for name, item in self._items.items():
            item.set_selected(name == key)
        self.sectionSelected.emit(key)

    def focus_search(self) -> None:
        self._search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._search.selectAll()

    def _filter(self, text: str) -> None:
        query = text.strip().lower()
        for item in self._items.values():
            item.setVisible(item.matches(query))


class SettingsPage(QFrame):
    """Two-column Settings layout: a sidebar and a scrollable content host."""

    def __init__(self, selected: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsPage")
        self._pages: dict[str, QWidget] = {}
        self._default = selected
        self._stack = QStackedWidget(self)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.sidebar = SettingsSidebar(selected, self)
        self.sidebar.sectionSelected.connect(self.show_section)
        row.addWidget(self.sidebar)
        row.addWidget(self._stack, 1)

    def register_settings_page(self, key: str, title: str, icon: str, widget: QWidget) -> None:
        if key in self._pages:
            raise ValueError(f"Settings page '{key}' is already registered.")
        self._pages[key] = widget
        self._stack.addWidget(widget)
        self.sidebar.add_item(key, title, icon)
        if key == self._default:
            self.show_section(key)

    def show_section(self, key: str) -> None:
        if key in self._pages:
            self._stack.setCurrentWidget(self._pages[key])

    def focus_search(self) -> None:
        self.sidebar.focus_search()


def scrollable(content: QWidget, parent: QWidget | None = None) -> QScrollArea:
    area = QScrollArea(parent)
    area.setObjectName("settingsScroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(content)
    return area


class GeneralPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("generalPage")

        body = QWidget()
        body.setObjectName("settingsContent")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)

        title = QLabel("General", body)
        title.setObjectName("settingsPageTitle")
        layout.addWidget(title)
        layout.addWidget(SettingsSeparator(body))
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(body, self))


class AppearancePage(QWidget):
    def __init__(
        self,
        store: SettingsStore,
        on_show_names: Callable[[bool], None],
        on_auto_collapse: Callable[[bool], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("appearancePage")
        self._store = store

        body = QWidget()
        body.setObjectName("settingsContent")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)

        title = QLabel("Appearance", body)
        title.setObjectName("settingsPageTitle")
        layout.addWidget(title)
        layout.addWidget(SettingsSeparator(body))

        self._selector = ThemeSelector(store.theme, body)
        self._selector.themeChanged.connect(self._apply_theme)
        theme_card = SettingsCard(
            "Theme",
            "This will apply to the entire application.",
            "theme",
            self._selector,
            body,
        )
        layout.addWidget(theme_card)

        bar_card = SettingsCard("App bar", "Customize your app bar layout and properties", "appbar", None, body)
        names = ToggleSwitch(store.show_app_names, bar_card)
        names.toggled.connect(self._set_show_names(on_show_names))
        bar_card.add_row(SettingRow("Show app names", "", names, bar_card))
        collapse = ToggleSwitch(store.auto_collapse_app_bar, bar_card)
        collapse.toggled.connect(self._set_auto_collapse(on_auto_collapse))
        bar_card.add_row(
            SettingRow(
                "Auto collapse app bar",
                "The app bar will automatically collapse after you select an app.",
                collapse,
                bar_card,
            )
        )
        layout.addWidget(bar_card)
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(body, self))

    def _apply_theme(self, theme: str) -> None:
        self._store.theme = theme
        resolved = ThemeManager.resolve(theme)
        window = self.window()
        change = getattr(window, "change_theme", None)
        if callable(change):
            change(resolved)

    def _set_show_names(self, callback: Callable[[bool], None]) -> Callable[[bool], None]:
        def handler(value: bool) -> None:
            self._store.show_app_names = value
            callback(value)

        return handler

    def _set_auto_collapse(self, callback: Callable[[bool], None]) -> Callable[[bool], None]:
        def handler(value: bool) -> None:
            self._store.auto_collapse_app_bar = value
            callback(value)

        return handler

