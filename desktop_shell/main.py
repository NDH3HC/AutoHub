"""Application entry point for the reusable desktop shell."""

from __future__ import annotations

import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.core.autostart import AutoStartService
from app.core.content_open import ContentOpenPolicy
from app.core.resources import resource_path, set_windows_app_user_model_id
from app.identity.directory import AdsiDirectoryReader
from app.identity.service import WindowsCurrentUserIdentityService
from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.settings.module import build_settings_module
from app.settings.store import SettingsStore
from app.testing.module import build_test_module
from app.theme.manager import ThemeManager


def main() -> int:
    set_windows_app_user_model_id()
    app = QApplication(sys.argv)
    app.setApplicationName("AutoHub")
    app.setOrganizationName("BOSCH-EJV")
    app_icon = QIcon(str(resource_path("app.ico")))
    app.setWindowIcon(app_icon)

    store = SettingsStore()
    ThemeManager.apply(app, ThemeManager.resolve(store.theme))

    window: MainWindow | None = None

    def show_names(value: bool) -> None:
        if window is not None:
            window.set_show_app_names(value)

    def auto_collapse(value: bool) -> None:
        if window is not None:
            window.set_auto_collapse_app_bar(value)

    def navigate(module_key: str, navigation_key: str) -> None:
        if window is not None:
            window.show_navigation(module_key, navigation_key)

    def on_keep_running_changed(_enabled: bool) -> None:
        if window is not None:
            window.refresh_tray()

    def on_hidden_to_tray() -> None:
        # Only the first hide per install shows the tip, so repeated closes stay quiet.
        if not store.keep_running_notice_shown and window is not None:
            store.keep_running_notice_shown = True
            window.show_tray_notice()

    registry = ModuleRegistry()
    for module in create_demo_modules():
        if module.key != "settings":
            registry.register(module)
    registry.register(build_test_module(navigate))
    registry.register(
        build_settings_module(
            store,
            show_names,
            auto_collapse,
            autostart=AutoStartService.for_current_process(),
            on_keep_running_changed=on_keep_running_changed,
        )
    )

    window = MainWindow(
        registry,
        keep_running_on_close=lambda: store.keep_running_on_close,
        tray_icon=app_icon,
        on_hidden_to_tray=on_hidden_to_tray,
        content_open_policy=ContentOpenPolicy(lambda: store.content_open_mode),
        identity_source=WindowsCurrentUserIdentityService(AdsiDirectoryReader()),
    )
    window.set_show_app_names(store.show_app_names)
    window.set_auto_collapse_app_bar(store.auto_collapse_app_bar)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
