"""Application entry point for the reusable desktop shell."""

from __future__ import annotations

import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.core.resources import resource_path, set_windows_app_user_model_id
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
    app.setWindowIcon(QIcon(str(resource_path("app.ico"))))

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

    registry = ModuleRegistry()
    for module in create_demo_modules():
        if module.key != "settings":
            registry.register(module)
    registry.register(build_test_module(navigate))
    registry.register(build_settings_module(store, show_names, auto_collapse))

    window = MainWindow(registry)
    window.set_show_app_names(store.show_app_names)
    window.set_auto_collapse_app_bar(store.auto_collapse_app_bar)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
