"""Application-wide theme registry; installs the generated stylesheet on the QApplication."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.theme.qss import build_stylesheet
from app.theme.tokens import DARK_TOKENS, LIGHT_TOKENS, METRICS, ThemeTokens


class ThemeManager:
    _themes: dict[str, ThemeTokens] = {DARK_TOKENS.name: DARK_TOKENS, LIGHT_TOKENS.name: LIGHT_TOKENS}
    _current = DARK_TOKENS.name

    @classmethod
    def register_theme(cls, tokens: ThemeTokens) -> None:
        cls._themes[tokens.name] = tokens

    @classmethod
    def current(cls) -> str:
        return cls._current

    @classmethod
    def tokens(cls, theme_name: str) -> ThemeTokens:
        return cls._themes[theme_name]

    @classmethod
    def resolve(cls, preference: str) -> str:
        if preference == "system":
            return cls._system_theme()
        return preference

    @classmethod
    def _system_theme(cls) -> str:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return LIGHT_TOKENS.name
        return DARK_TOKENS.name

    @classmethod
    def apply(cls, app: QApplication, theme_name: str = "dark") -> None:
        tokens = cls._themes.get(theme_name.lower())
        if tokens is None:
            available = ", ".join(cls._themes)
            raise ValueError(f"Unknown theme '{theme_name}'. Choose from: {available}.")
        app.setStyleSheet(build_stylesheet(tokens, METRICS))
        app.setProperty("themeName", tokens.name)
        cls._current = tokens.name
