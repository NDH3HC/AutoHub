"""Persisted user preferences backed by QSettings."""

from __future__ import annotations

from PySide6.QtCore import QSettings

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
