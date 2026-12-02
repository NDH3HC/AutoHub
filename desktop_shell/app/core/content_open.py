"""Where supported content opens. Shared policy behind General > Opening content in AutoHub windows."""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum


class ContentOpenMode(Enum):
    MAIN_WINDOW = "main_window"
    NEW_WINDOW = "new_window"

    @classmethod
    def from_value(cls, value: object) -> ContentOpenMode:
        """Unknown or missing stored values fall back to the backward-compatible main window."""
        for mode in cls:
            if mode.value == value:
                return mode
        return cls.MAIN_WINDOW


class ContentOpenPolicy:
    def __init__(self, read_mode: Callable[[], ContentOpenMode] | None = None) -> None:
        self._read_mode = read_mode or (lambda: ContentOpenMode.MAIN_WINDOW)

    def get_content_open_mode(self) -> ContentOpenMode:
        return self._read_mode()

    def resolve(self, *, supports_new_window: bool) -> ContentOpenMode:
        """NEW_WINDOW only for flows that declare detached support. No flow declares it yet."""
        if self.get_content_open_mode() is ContentOpenMode.NEW_WINDOW and supports_new_window:
            return ContentOpenMode.NEW_WINDOW
        return ContentOpenMode.MAIN_WINDOW
