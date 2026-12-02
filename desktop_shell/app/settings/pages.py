"""Settings module pages: a sidebar, a page host, and the Appearance page."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.autostart import UNSUPPORTED_MESSAGE, AutoStartError, AutoStartService
from app.settings.controls import (
    ContentOpenSelector,
    SettingRow,
    SettingsCard,
    SettingsSeparator,
    ThemeSelector,
    ToggleSwitch,
)
from app.settings.store import SettingsStore
from app.shell.widgets import set_flag
from app.theme.icons import draw_icon
from app.theme.manager import ThemeManager


@dataclass(frozen=True, slots=True)
class SearchEntry:
    """A findable Settings destination. `page` is the Settings page key; `target` is an optional child inside it."""

    label: str
    page: str
    target: str = ""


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
    searchResultSelected = Signal(object)

    def __init__(self, selected: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsSidebar")
        self.setFixedWidth(280)
        self._items: dict[str, SettingsSidebarItem] = {}
        self._entries: list[SearchEntry] = []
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

        self._results_layout = QVBoxLayout()
        self._results_layout.setSpacing(4)
        layout.addLayout(self._results_layout)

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

    def add_search_entries(self, entries: Iterable[SearchEntry]) -> None:
        self._entries.extend(entries)
        self._rebuild_results(self._search.text())

    def highlight(self, key: str) -> None:
        """Move the selection highlight without emitting `sectionSelected`."""
        self._selected = key
        for name, item in self._items.items():
            item.set_selected(name == key)

    def select(self, key: str) -> None:
        self.highlight(key)
        self.sectionSelected.emit(key)

    def focus_search(self) -> None:
        self._search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._search.selectAll()

    def _filter(self, text: str) -> None:
        query = text.strip().lower()
        for item in self._items.values():
            item.setVisible(item.matches(query))
        self._rebuild_results(text)

    def _rebuild_results(self, text: str) -> None:
        """Matches static labels only; no setting value is searched or shown here."""
        while True:
            item = self._results_layout.takeAt(0)
            if item is None:
                break
            if item.widget() is not None:
                item.widget().deleteLater()
        query = text.strip().lower()
        if not query:
            return
        for entry in self._entries:
            if query not in entry.label.lower():
                continue
            button = QPushButton(entry.label, self)
            button.setObjectName("settingsSearchResult")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, found=entry: self.searchResultSelected.emit(found))
            self._results_layout.addWidget(button)


class SettingsPage(QFrame):
    """Two-column Settings layout: a sidebar and a scrollable content host."""

    def __init__(self, selected: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsPage")
        self._pages: dict[str, QWidget] = {}
        self._default = selected
        self._current: str | None = None
        self._stack = QStackedWidget(self)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.sidebar = SettingsSidebar(selected, self)
        self.sidebar.sectionSelected.connect(self.show_section)
        self.sidebar.searchResultSelected.connect(self._on_search_result)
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

    def register_search_entries(self, entries: Iterable[SearchEntry]) -> None:
        self.sidebar.add_search_entries(entries)

    def show_section(self, key: str) -> bool:
        """Switch sections. A current page with unsaved work can refuse; the previous section then stays selected."""
        target = self._pages.get(key)
        if target is None:
            return False
        current = self._stack.currentWidget()
        if target is not current and not _may_leave(current):
            if self._current is not None:
                self.sidebar.highlight(self._current)
            return False
        self._current = key
        self.sidebar.highlight(key)
        self._stack.setCurrentWidget(target)
        return True

    def open_default(self) -> bool:
        """External entry point: show the default section (General) and drop any previous child.

        Goes through show_section, so a dirty child keeps its guard and the page is reused, not rebuilt.
        """
        return self.show_section(self._default)

    def open_target(self, key: str, target: str) -> None:
        """Open a Settings destination, such as a Privacy child, inside this Settings page."""
        if not self.show_section(key):
            return
        opener = getattr(self._pages[key], "open_target", None)
        if callable(opener):
            opener(target)

    def _on_search_result(self, entry: SearchEntry) -> None:
        self.open_target(entry.page, entry.target)

    def focus_search(self) -> None:
        self.sidebar.focus_search()


def _may_leave(widget: QWidget | None) -> bool:
    hook = getattr(widget, "prepare_leave", None)
    return bool(hook()) if callable(hook) else True


def scrollable(content: QWidget, parent: QWidget | None = None) -> QScrollArea:
    area = QScrollArea(parent)
    area.setObjectName("settingsScroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(content)
    return area


class GeneralPage(QWidget):
    """System card and content-open card. The Windows Run entry is the source of truth for auto-start."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        store: SettingsStore,
        autostart: AutoStartService | None = None,
        on_keep_running_changed: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("generalPage")
        self._store = store
        self._autostart = autostart or AutoStartService.unsupported()
        self._on_keep_running_changed = on_keep_running_changed or (lambda _value: None)

        body = QWidget()
        body.setObjectName("settingsContent")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)

        title = QLabel("General", body)
        title.setObjectName("settingsPageTitle")
        layout.addWidget(title)
        layout.addWidget(SettingsSeparator(body))

        system = SettingsCard("System", "", "general", None, body)
        self._auto_start = QCheckBox("Auto-start AutoHub", system)
        self._auto_start.setObjectName("settingsCheck")
        self._auto_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self._auto_start.clicked.connect(self._on_auto_start_clicked)
        self._keep_running = QCheckBox("On close, keep the application running", system)
        self._keep_running.setObjectName("settingsCheck")
        self._keep_running.setCursor(Qt.CursorShape.PointingHandCursor)
        self._keep_running.setChecked(store.keep_running_on_close)
        self._keep_running.clicked.connect(self._on_keep_running_clicked)
        self._notice = QLabel("", system)
        self._notice.setObjectName("settingsNotice")
        self._notice.setWordWrap(True)
        self._notice.setVisible(False)
        system.add_widget(self._auto_start)
        system.add_widget(self._keep_running)
        system.add_widget(self._notice)
        layout.addWidget(system)

        content = SettingsCard(
            "Opening content in AutoHub windows",
            "Choose where supported content opens.",
            "appbar",
            None,
            body,
        )
        self._selector = ContentOpenSelector(store.content_open_mode, content)
        self._selector.modeChanged.connect(self._on_content_mode_changed)
        content.add_widget(self._selector)
        layout.addWidget(content)
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(body, self))
        self._reconcile_auto_start()

    def _reconcile_auto_start(self) -> None:
        """Shows the real Windows state; a stored value that disagrees with the OS is corrected, not trusted."""
        self._show_notice("")
        if not self._autostart.is_supported:
            self._auto_start.setChecked(False)
            self._auto_start.setEnabled(False)
            self._store.auto_start = False
            self._show_notice(UNSUPPORTED_MESSAGE)
            return
        try:
            actual = self._autostart.is_enabled()
        except AutoStartError as error:
            self._auto_start.setChecked(False)
            self._show_notice(str(error))
            return
        if self._store.auto_start and not actual:
            self._show_notice("Auto-start was turned off because the Windows startup entry is missing.")
        self._store.auto_start = actual
        self._auto_start.setChecked(actual)

    def _on_auto_start_clicked(self, checked: bool) -> None:
        try:
            if checked:
                self._autostart.enable()
            else:
                self._autostart.disable()
        except AutoStartError as error:
            self._show_notice(str(error))
            self._auto_start.setChecked(self._os_state())
            return
        self._store.auto_start = checked
        self._show_notice("")

    def _os_state(self) -> bool:
        try:
            return self._autostart.is_enabled()
        except AutoStartError:
            return False

    def _on_keep_running_clicked(self, checked: bool) -> None:
        self._store.keep_running_on_close = checked
        self._on_keep_running_changed(checked)

    def _on_content_mode_changed(self, mode: object) -> None:
        self._store.content_open_mode = mode  # type: ignore[assignment]

    def _show_notice(self, text: str) -> None:
        self._notice.setText(text)
        self._notice.setVisible(bool(text))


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

