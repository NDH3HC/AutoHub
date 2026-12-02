"""Defers the Privacy page and its credential backend until the page is first shown."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app.core.security.credential_store import CredentialStoreError


class LazyPrivacyPage(QWidget):
    """Builds the real page on first show, so the Windows backend loads only when Privacy is opened."""

    def __init__(self, build: Callable[[QWidget], QWidget], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build = build
        self._page: QWidget | None = None
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)

    def showEvent(self, event: QEvent) -> None:  # noqa: N802
        self._ensure()
        super().showEvent(event)

    def prepare_leave(self) -> bool:
        """Forwarded by Settings before switching sections; a page that was never built has nothing to protect."""
        hook = getattr(self._page, "prepare_leave", None)
        return bool(hook()) if callable(hook) else True

    def open_target(self, target: str) -> None:
        self._ensure()
        opener = getattr(self._page, "open_target", None)
        if callable(opener):
            opener(target)

    def _ensure(self) -> None:
        if self._page is None:
            self._page = self._create()
            self._layout.addWidget(self._page)

    def _create(self) -> QWidget:
        try:
            return self._build(self)
        except CredentialStoreError:
            return _unavailable(self)


def _unavailable(parent: QWidget) -> QWidget:
    message = QLabel(
        "Excel workbook passwords are unavailable because Windows Credential Manager support could not be loaded.",
        parent,
    )
    message.setObjectName("settingRowDescription")
    message.setWordWrap(True)
    message.setContentsMargins(32, 28, 32, 28)
    return message
