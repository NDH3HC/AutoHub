"""Persisted user preferences backed by QSettings."""

from __future__ import annotations

from PySide6.QtCore import QSettings

from app.core.content_open import ContentOpenMode

THEME_SYSTEM = "system"
THEME_LIGHT = "light"
THEME_DARK = "dark"
THEMES = (THEME_SYSTEM, THEME_LIGHT, THEME_DARK)


class SettingsStore:
    def __init__(self, settings: QSettings | None = None) -> None:
        self._settings = settings or QSettings()

    @property
    def theme(self) -> str:
        value = str(self._settings.value("appearance/theme", THEME_DARK))
        return value if value in THEMES else THEME_DARK

    @theme.setter
    def theme(self, value: str) -> None:
        if value not in THEMES:
            raise ValueError(f"Unknown theme preference '{value}'.")
        self._settings.setValue("appearance/theme", value)

    @property
    def show_app_names(self) -> bool:
        return self._settings.value("appbar/show_names", False, type=bool)

    @show_app_names.setter
    def show_app_names(self, value: bool) -> None:
        self._settings.setValue("appbar/show_names", value)

    @property
    def auto_collapse_app_bar(self) -> bool:
        return self._settings.value("appbar/auto_collapse", False, type=bool)

    @auto_collapse_app_bar.setter
    def auto_collapse_app_bar(self, value: bool) -> None:
        self._settings.setValue("appbar/auto_collapse", value)

    @property
    def auto_start(self) -> bool:
        """Last applied preference. Windows Run registration is authoritative; the page reconciles against it."""
        return self._settings.value("general/auto_start", False, type=bool)

    @auto_start.setter
    def auto_start(self, value: bool) -> None:
        self._settings.setValue("general/auto_start", value)

    @property
    def keep_running_on_close(self) -> bool:
        return self._settings.value("general/keep_running_on_close", False, type=bool)

    @keep_running_on_close.setter
    def keep_running_on_close(self, value: bool) -> None:
        self._settings.setValue("general/keep_running_on_close", value)

    @property
    def keep_running_notice_shown(self) -> bool:
        return self._settings.value("general/keep_running_notice_shown", False, type=bool)

    @keep_running_notice_shown.setter
    def keep_running_notice_shown(self, value: bool) -> None:
        self._settings.setValue("general/keep_running_notice_shown", value)

    @property
    def content_open_mode(self) -> ContentOpenMode:
        return ContentOpenMode.from_value(self._settings.value("general/content_open_mode", ContentOpenMode.MAIN_WINDOW.value))

    @content_open_mode.setter
    def content_open_mode(self, value: ContentOpenMode) -> None:
        self._settings.setValue("general/content_open_mode", ContentOpenMode(value).value)
