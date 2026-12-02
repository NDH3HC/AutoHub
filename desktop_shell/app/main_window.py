"""Frameless main window that wires the title bar, app bar, navigation panel, and content area."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QRegion,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QMainWindow, QVBoxLayout, QWidget

from app.core.content_open import ContentOpenPolicy
from app.core.trusted_uri import ACCOUNT_INFO_URI, open_trusted_uri
from app.identity.account_controller import AccountController
from app.identity.service import CurrentUserIdentitySource
from app.jobs.office_job import shutdown_office_jobs
from app.models import ModuleDefinition
from app.modules.registry import ModuleRegistry
from app.navigation_history import NavigationHistory
from app.shell.always_on_top import AlwaysOnTopError, is_window_always_on_top, set_window_always_on_top
from app.shell.app_bar import AppBar
from app.shell.content_area import ContentArea
from app.shell.edge_resizer import EdgeResizer
from app.shell.navigation_panel import NavigationPanel
from app.shell.shortcut_manager import ShortcutManager
from app.shell.title_bar import TitleBar
from app.shell.tray import TrayController
from app.theme.manager import ThemeManager
from app.theme.tokens import METRICS

Location = tuple[str, str]
_OFFICE_SHUTDOWN_TIMEOUT_MS = 3000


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
    alwaysOnTopChanged = Signal(bool)

    def __init__(
        self,
        registry: ModuleRegistry,
        parent: QWidget | None = None,
        *,
        keep_running_on_close: Callable[[], bool] | None = None,
        tray_icon: QIcon | None = None,
        on_hidden_to_tray: Callable[[], None] | None = None,
        content_open_policy: ContentOpenPolicy | None = None,
        identity_source: CurrentUserIdentitySource | None = None,
    ) -> None:
        super().__init__(parent)
        if not len(registry):
            raise ValueError("Register at least one module before creating the main window.")
        self._registry = registry
        # Session-only: the pin is not persisted and every launch starts unpinned.
        self._always_on_top = False
        self._auto_collapse_app_bar = False
        self._keep_running_on_close = keep_running_on_close or (lambda: False)
        self._on_hidden_to_tray = on_hidden_to_tray or (lambda: None)
        self._content_open_policy = content_open_policy or ContentOpenPolicy()
        self._explicit_exit = False
        self._tray: TrayController | None = None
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
        # Without an identity source the account card shows a generic fallback and never reads the directory.
        self._account = AccountController(identity_source, self)
        self._account.viewChanged.connect(self.title_bar.set_account_view)
        self._account.avatarChanged.connect(self._on_account_avatar)
        self.title_bar.set_account_view(self._account.view)
        self.title_bar.viewAccountRequested.connect(self._open_account_settings)
        for module in registry.all():
            if module.show_in_app_bar:
                self.app_bar.add_module(module)
        self._edge_resizer = EdgeResizer(self)
        self._shortcuts = ShortcutManager(self)
        self._register_shortcuts()
        if tray_icon is not None:
            self._tray = TrayController(tray_icon, self)
            self._tray.restoreRequested.connect(self.restore_from_tray)
            self._tray.exitRequested.connect(self.request_exit)
            self.refresh_tray()
        self.select_module(registry.all()[0].key)

    def register_module(self, module: ModuleDefinition) -> None:
        self._registry.register(module)
        if module.show_in_app_bar:
            self.app_bar.add_module(module)
        self._shortcuts.update_app_bar()

    def select_module(self, key: str) -> None:
        self._show(key, self._navigation_keys.get(key), record=True)
        if self._auto_collapse_app_bar and self.app_bar.expanded:
            self.toggle_app_bar()

    def open_settings(self) -> None:
        """Single entry point for Settings. Entering from outside always lands on General; Back returns to the previous page."""
        if self._current_module_key == "settings":
            return
        self._show("settings", None, record=True)
        settings_page = self.content_area.current_page()
        open_default = getattr(settings_page, "open_default", None)
        if callable(open_default):
            open_default()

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

    @property
    def always_on_top(self) -> bool:
        return self._always_on_top

    def toggle_always_on_top(self) -> None:
        """Single toggle path for the More menu item and its Ctrl+Shift+T shortcut."""
        self.set_always_on_top(not self._always_on_top)

    def set_always_on_top(self, enabled: bool) -> None:
        """Applies the native Z-order first; the logical state changes only after that succeeds."""
        if enabled == self._always_on_top:
            return
        # A minimized window takes its pin on restore; changeEvent applies it.
        if not self.isMinimized() and not self._apply_native_always_on_top(enabled):
            self.title_bar.set_pinned(self._always_on_top)
            return
        self._set_always_on_top_state(enabled)

    def _set_always_on_top_state(self, enabled: bool) -> None:
        if enabled == self._always_on_top:
            return
        self._always_on_top = enabled
        self.alwaysOnTopChanged.emit(enabled)

    def _apply_native_always_on_top(self, enabled: bool) -> bool:
        try:
            set_window_always_on_top(self, enabled)
        except AlwaysOnTopError:
            return False
        return True

    def _reconcile_always_on_top(self) -> None:
        """Re-asserts a pending pin on the native window; adopts the native state if the OS refuses."""
        if self.isMinimized() or is_window_always_on_top(self) == self._always_on_top:
            return
        if not self._apply_native_always_on_top(self._always_on_top):
            self._set_always_on_top_state(is_window_always_on_top(self))

    @property
    def content_open_policy(self) -> ContentOpenPolicy:
        return self._content_open_policy

    def refresh_tray(self) -> None:
        """Keeps the one tray icon in step with the keep-running preference; never creates a second icon."""
        if self._tray is None:
            return
        if self._keep_running_active():
            self._tray.show()
        else:
            self._tray.hide()

    def show_tray_notice(self) -> None:
        if self._tray is not None:
            self._tray.show_notice()

    def restore_from_tray(self) -> None:
        """Re-shows the same window; page, module, and history state are untouched."""
        state = self.windowState()
        if state & Qt.WindowState.WindowMinimized:
            self.setWindowState(state & ~Qt.WindowState.WindowMinimized)
        self.show()
        self._reconcile_always_on_top()
        self.raise_()
        self.activateWindow()

    def request_exit(self) -> None:
        """Real shutdown from the tray Exit action; closeEvent sees the flag and never hides to tray."""
        self._explicit_exit = True
        # Bounded wait: a blocked Office call must not keep the process alive after the user chose Exit.
        shutdown_office_jobs(_OFFICE_SHUTDOWN_TIMEOUT_MS)
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _keep_running_active(self) -> bool:
        # Without a usable tray there is no way back to a hidden window, so the close exits normally.
        return self._keep_running_on_close() and self._tray is not None and self._tray.is_available()

    def toggle_app_bar(self) -> None:
        self.app_bar.set_expanded(not self.app_bar.expanded)
        self.title_bar.set_app_bar_expanded(self.app_bar.expanded)

    def change_theme(self, theme_name: str) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            ThemeManager.apply(app, theme_name)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Single close policy for the window: X hides to tray when enabled; explicit exit and the default close both quit."""
        if self._explicit_exit or not self._keep_running_active():
            if self._tray is not None:
                self._tray.hide()
            event.accept()
            return
        event.ignore()
        self.refresh_tray()
        self.hide()
        self._on_hidden_to_tray()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title_bar"):
            maximized = self.isMaximized()
            self.title_bar.set_maximized(maximized)
            self._root.set_maximized(maximized)
            self._border_overlay.set_radius(self._root.radius)
            # Applies a pin that was chosen while minimized.
            self._reconcile_always_on_top()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_border_overlay"):
            self._border_overlay.setGeometry(self.rect())
            self._border_overlay.raise_()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        # Starts the one account lookup for this session. Later shows do nothing.
        self._account.start()

    def _on_account_avatar(self, image: object) -> None:
        if isinstance(image, QImage):
            self.title_bar.set_account_avatar(image)

    def _open_account_settings(self) -> None:
        open_trusted_uri(ACCOUNT_INFO_URI)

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
        self.title_bar.settingsRequested.connect(lambda: self.open_settings())
        self.title_bar.searchChanged.connect(self.content_area.set_search_query)
        self.app_bar.moduleSelected.connect(self.select_module)
        self.navigation_panel.navigationSelected.connect(self._on_navigation_selected)
        # Single state source: MainWindow owns the pin; the More item and title-bar indicator only mirror it.
        self.alwaysOnTopChanged.connect(self.title_bar.set_pinned)
        self.title_bar.unpinRequested.connect(lambda: self.set_always_on_top(False))
        # Menu actions carry their own shortcuts; adding them to the window keeps those shortcuts active while the menu is closed.
        pin = self.title_bar.pin_action()
        pin.triggered.connect(self._on_pin_triggered)
        self.addAction(pin)
        self.addAction(self.title_bar.settings_action())

    def _on_pin_triggered(self, _checked: bool = False) -> None:
        self.toggle_always_on_top()

    def _on_navigation_selected(self, module_key: str, navigation_key: str) -> None:
        self._show(module_key, navigation_key, record=True)

    def show_navigation(self, module_key: str, navigation_key: str) -> None:
        self._show(module_key, navigation_key, record=True)

    def _register_shortcuts(self) -> None:
        self._shortcuts.register("search", "Ctrl+E", self.title_bar.search_box.activate)
        self._shortcuts.register("settings-search", "Ctrl+F", self._focus_settings_search)
        self._shortcuts.register("search-exit", "Esc", self._exit_search)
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
