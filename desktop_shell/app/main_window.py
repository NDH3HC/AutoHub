"""Frameless main window that wires the title bar, app bar, navigation panel, and content area."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen, QRegion, QResizeEvent
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QMainWindow, QVBoxLayout, QWidget

from app.models import ModuleDefinition
from app.modules.registry import ModuleRegistry
from app.navigation_history import NavigationHistory
from app.shell.app_bar import AppBar
from app.shell.content_area import ContentArea
from app.shell.edge_resizer import EdgeResizer
from app.shell.navigation_panel import NavigationPanel
from app.shell.shortcut_manager import ShortcutManager
from app.shell.title_bar import TitleBar
from app.theme.manager import ThemeManager
from app.theme.tokens import METRICS

Location = tuple[str, str]


class WindowBorderOverlay(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._radius = float(METRICS.window_radius)

    def set_radius(self, radius: float) -> None:
        self._radius = radius
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(tokens.border_strong), METRICS.window_border_width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        inset = METRICS.window_border_width / 2
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        painter.drawRoundedRect(rect, self._radius, self._radius)
        painter.end()


class RoundedRootFrame(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("windowRoot")
        self._radius = float(METRICS.window_radius)

    @property
    def radius(self) -> float:
        return self._radius

    def set_maximized(self, maximized: bool) -> None:
        self._radius = 0.0 if maximized else float(METRICS.window_radius)
        self._apply_clip()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_clip()

    def _outline(self) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self._radius, self._radius)
        return path

    def _apply_clip(self) -> None:
        if self._radius == 0.0:
            self.clearMask()
            return
        self.setMask(QRegion(self._outline().toFillPolygon().toPolygon()))

    def paintEvent(self, event: QPaintEvent) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(self._outline(), QColor(tokens.content_bg))
        painter.end()


class MainWindow(QMainWindow):
    def __init__(self, registry: ModuleRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if not len(registry):
            raise ValueError("Register at least one module before creating the main window.")
        self._registry = registry
        self._auto_collapse_app_bar = False
        self._navigation_keys: dict[str, str] = {}
        self._current_module_key: str | None = None
        self._history: NavigationHistory[Location] = NavigationHistory()
        self.setWindowTitle("AutoHub | Container Automation")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(METRICS.window_min_width, METRICS.window_min_height)
        self.resize(METRICS.window_width, METRICS.window_height)
        self._build_ui()
        self._connect_signals()
        for module in registry.all():
            self.app_bar.add_module(module)
        self._edge_resizer = EdgeResizer(self)
        self._shortcuts = ShortcutManager(self)
        self._register_shortcuts()
        self.select_module(registry.all()[0].key)

    def register_module(self, module: ModuleDefinition) -> None:
        self._registry.register(module)
        self.app_bar.add_module(module)
        self._shortcuts.update_app_bar()

    def select_module(self, key: str) -> None:
        self._show(key, self._navigation_keys.get(key), record=True)
        if self._auto_collapse_app_bar and self.app_bar.expanded:
            self.toggle_app_bar()

    def set_auto_collapse_app_bar(self, enabled: bool) -> None:
        self._auto_collapse_app_bar = enabled

    def set_show_app_names(self, show: bool) -> None:
        self.app_bar.set_show_names(show)

    def go_back(self) -> None:
        self._restore(self._history.back())

    def go_forward(self) -> None:
        self._restore(self._history.forward())

    def toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def toggle_app_bar(self) -> None:
        self.app_bar.set_expanded(not self.app_bar.expanded)
        self.title_bar.set_app_bar_expanded(self.app_bar.expanded)

    def change_theme(self, theme_name: str) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            ThemeManager.apply(app, theme_name)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title_bar"):
            maximized = self.isMaximized()
            self.title_bar.set_maximized(maximized)
            self._root.set_maximized(maximized)
            self._border_overlay.set_radius(self._root.radius)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_border_overlay"):
            self._border_overlay.setGeometry(self.rect())
            self._border_overlay.raise_()

    def _build_ui(self) -> None:
        self._root = RoundedRootFrame(self)
        self._border_overlay = WindowBorderOverlay(self)
        root_layout = QVBoxLayout(self._root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.title_bar = TitleBar(self._root)
        body = QFrame(self._root)
        body.setObjectName("shellBody")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        self.app_bar = AppBar(body)
        self.navigation_panel = NavigationPanel(body)
        self.content_area = ContentArea(body)
        body_layout.addWidget(self.app_bar)
        body_layout.addWidget(self.navigation_panel)
        body_layout.addWidget(self.content_area, 1)

        root_layout.addWidget(self.title_bar)
        root_layout.addWidget(body, 1)
        self.setCentralWidget(self._root)
        self._border_overlay.setGeometry(self.rect())
        self._border_overlay.raise_()

    def _connect_signals(self) -> None:
        self.title_bar.toggleAppBarRequested.connect(self.toggle_app_bar)
        self.title_bar.backRequested.connect(self.go_back)
        self.title_bar.forwardRequested.connect(self.go_forward)
        self.title_bar.minimizeRequested.connect(self.showMinimized)
        self.title_bar.maximizeRequested.connect(self.toggle_maximized)
        self.title_bar.closeRequested.connect(self.close)
        self.title_bar.searchChanged.connect(self.content_area.set_search_query)
        self.app_bar.moduleSelected.connect(self.select_module)
        self.navigation_panel.navigationSelected.connect(self._on_navigation_selected)

    def _on_navigation_selected(self, module_key: str, navigation_key: str) -> None:
        self._show(module_key, navigation_key, record=True)

    def show_navigation(self, module_key: str, navigation_key: str) -> None:
        self._show(module_key, navigation_key, record=True)

    def _register_shortcuts(self) -> None:
        self._shortcuts.register("search", "Ctrl+E", self.title_bar.search_box.activate)
        self._shortcuts.register("settings-search", "Ctrl+F", self._focus_settings_search)
        self._shortcuts.register("search-exit", "Esc", self._exit_search)
        self._shortcuts.register("test-run", "Ctrl+Return", self._run_test_suite)
        self._shortcuts.bind_app_bar(self.app_bar, self.select_module, self._module_title)

    def _module_title(self, key: str) -> str:
        return self._registry.get(key).label

    def _focus_settings_search(self) -> None:
        if self._current_module_key != "settings":
            return
        focus = getattr(self.content_area.current_page(), "focus_search", None)
        if callable(focus):
            focus()

    def _exit_search(self) -> None:
        if QApplication.activePopupWidget() is not None:
            return
        if self.title_bar.search_box.is_active:
            self.title_bar.search_box.deactivate()
            return
        self._forward_to_test_page("cancel_run")

    def _run_test_suite(self) -> None:
        self._forward_to_test_page("run_selected")

    def _forward_to_test_page(self, method: str) -> None:
        if self._current_module_key != "test":
            return
        target = getattr(self.content_area.current_page(), method, None)
        if callable(target):
            target()

    def _restore(self, location: Location | None) -> None:
        if location is not None:
            self._show(location[0], location[1], record=False)

    def _show(self, module_key: str, navigation_key: str | None, *, record: bool) -> None:
        module = self._registry.get(module_key)
        valid_keys = {entry.key for entry in module.navigation}
        entry_key = navigation_key if navigation_key in valid_keys else module.navigation[0].key
        entry = next(entry for entry in module.navigation if entry.key == entry_key)

        self._navigation_keys[module_key] = entry_key
        self._current_module_key = module_key
        self.app_bar.select_module(module_key)
        self.navigation_panel.setVisible(module.show_navigation)
        if module.show_navigation:
            if self.navigation_panel.module_key != module_key:
                self.navigation_panel.set_module(module, entry_key)
            else:
                self.navigation_panel.select_navigation(entry_key)
        self.content_area.show_selection(module, entry)

        if record:
            self._history.visit((module_key, entry_key))
        self.title_bar.set_history_state(self._history.can_go_back, self._history.can_go_forward)
