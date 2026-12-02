"""Settings module definition that plugs the Settings pages into the shell."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QWidget

from app.core.autostart import AutoStartService
from app.models import ModuleDefinition, NavigationEntry
from app.settings.pages import AppearancePage, GeneralPage, SearchEntry, SettingsPage
from app.settings.privacy.credentials import build_excel_password_store, build_powerpoint_password_store
from app.settings.privacy.lazy_privacy import LazyPrivacyPage
from app.settings.privacy.privacy_page import CARD_TITLE, POWERPOINT_CARD_TEXT, PrivacyPage
from app.settings.store import SettingsStore

DEFAULT_SECTION = "general"


def _build_privacy(parent: QWidget) -> QWidget:
    return PrivacyPage(build_excel_password_store(), parent, powerpoint_store=build_powerpoint_password_store())


def privacy_search_entries() -> tuple[SearchEntry, ...]:
    """Labels are the visible card titles, so search and the cards cannot drift apart."""
    return (
        SearchEntry("Privacy", "privacy"),
        SearchEntry(CARD_TITLE, "privacy", "excel"),
        SearchEntry(POWERPOINT_CARD_TEXT.title, "privacy", "powerpoint"),
    )


def general_search_entries() -> tuple[SearchEntry, ...]:
    """Static labels only; no setting value or system path is indexed."""
    return (
        SearchEntry("Auto-start AutoHub", "general"),
        SearchEntry("On close, keep the application running", "general"),
        SearchEntry("Opening content in AutoHub windows", "general"),
        SearchEntry("Main window", "general"),
        SearchEntry("New window", "general"),
    )


def build_settings_module(
    store: SettingsStore,
    on_show_names: Callable[[bool], None],
    on_auto_collapse: Callable[[bool], None],
    *,
    autostart: AutoStartService | None = None,
    on_keep_running_changed: Callable[[bool], None] | None = None,
) -> ModuleDefinition:
    def page_factory(_module: ModuleDefinition, _entry: NavigationEntry) -> QWidget:
        page = SettingsPage(DEFAULT_SECTION)
        general = GeneralPage(
            page,
            store=store,
            autostart=autostart,
            on_keep_running_changed=on_keep_running_changed,
        )
        page.register_settings_page(DEFAULT_SECTION, "General", "general", general)
        appearance = AppearancePage(store, on_show_names, on_auto_collapse, page)
        page.register_settings_page("appearance", "Appearance", "theme", appearance)
        page.register_settings_page("privacy", "Privacy", "lock", LazyPrivacyPage(_build_privacy, page))
        page.register_search_entries(general_search_entries())
        page.register_search_entries(privacy_search_entries())
        return page

    return ModuleDefinition(
        key="settings",
        label="Settings",
        icon="settings",
        navigation=(NavigationEntry(key="overview", label="Settings", icon="settings"),),
        page_factory=page_factory,
        show_navigation=False,
        show_in_app_bar=False,
    )
