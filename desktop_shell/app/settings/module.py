"""Settings module definition that plugs the Settings pages into the shell."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QWidget

from app.models import ModuleDefinition, NavigationEntry
from app.settings.pages import AppearancePage, GeneralPage, SettingsPage
from app.settings.privacy.credentials import build_excel_password_store, build_powerpoint_password_store
from app.settings.privacy.lazy_privacy import LazyPrivacyPage
from app.settings.privacy.privacy_page import PrivacyPage
from app.settings.store import SettingsStore


def _build_privacy(parent: QWidget) -> QWidget:
    return PrivacyPage(build_excel_password_store(), parent, powerpoint_store=build_powerpoint_password_store())


def build_settings_module(
    store: SettingsStore,
    on_show_names: Callable[[bool], None],
    on_auto_collapse: Callable[[bool], None],
) -> ModuleDefinition:
    def page_factory(_module: ModuleDefinition, _entry: NavigationEntry) -> QWidget:
        page = SettingsPage("appearance")
        page.register_settings_page("general", "General", "general", GeneralPage(page))
        appearance = AppearancePage(store, on_show_names, on_auto_collapse, page)
        page.register_settings_page("appearance", "Appearance", "theme", appearance)
        page.register_settings_page("privacy", "Privacy", "lock", LazyPrivacyPage(_build_privacy, page))
        return page

    return ModuleDefinition(
        key="settings",
        label="Settings",
        icon="settings",
        navigation=(NavigationEntry(key="overview", label="Settings", icon="settings"),),
        page_factory=page_factory,
        show_navigation=False,
    )
