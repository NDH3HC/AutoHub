"""Central keyboard shortcut registry; each shortcut delegates to an existing shell command."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLineEdit, QMainWindow, QTextEdit

from app.shell.app_bar import AppBar

_APP_BAR_SLOTS = 9
_TEXT_INPUTS = (QLineEdit, QTextEdit)


class ShortcutManager:
    def __init__(self, window: QMainWindow) -> None:
        self._window = window
        self._shortcuts: dict[str, QShortcut] = {}
        self._app_bar: AppBar | None = None
        self._app_bar_keys: list[str] = []
        self._select_module: Callable[[str], None] | None = None
        self._title_of: Callable[[str], str] | None = None

    def register(self, name: str, sequence: str, handler: Callable[[], None]) -> None:
        if name in self._shortcuts:
            raise ValueError(f"Shortcut '{name}' is already registered.")
        shortcut = self._make(sequence)
        shortcut.activated.connect(handler)
        self._shortcuts[name] = shortcut

    def bind_app_bar(
        self,
        app_bar: AppBar,
        select_module: Callable[[str], None],
        title_of: Callable[[str], str],
    ) -> None:
        self._app_bar = app_bar
        self._select_module = select_module
        self._title_of = title_of
        for slot in range(_APP_BAR_SLOTS):
            shortcut = self._make(f"Ctrl+{slot + 1}")
            shortcut.activated.connect(lambda index=slot: self._activate_slot(index))
            self._shortcuts[f"appbar-{slot + 1}"] = shortcut
        self.update_app_bar()

    def update_app_bar(self) -> None:
        if self._app_bar is None or self._title_of is None:
            return
        keys = list(self._app_bar.module_keys())[:_APP_BAR_SLOTS]
        self._app_bar_keys = keys
        hints = {key: f"{self._title_of(key)} (Ctrl+{slot + 1})" for slot, key in enumerate(keys)}
        self._app_bar.set_shortcut_hints(hints)

    def _make(self, sequence: str) -> QShortcut:
        shortcut = QShortcut(QKeySequence(sequence), self._window)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        return shortcut

    def _activate_slot(self, index: int) -> None:
        if self._select_module is None or index >= len(self._app_bar_keys) or _text_input_focused():
            return
        self._select_module(self._app_bar_keys[index])


def _text_input_focused() -> bool:
    focus = QApplication.focusWidget()
    return isinstance(focus, _TEXT_INPUTS)
