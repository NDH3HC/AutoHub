"""Shows the Excel or PPTX page for one Test navigation entry, following the active suite. UI only."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

class SuiteSwitcher(QWidget):
    """Holds one page per suite and shows the one for the session's active suite.

    Both pages stay alive, so each keeps its own state when the user moves between suites.
    """

    def __init__(
        self,
        pages: dict[str, QWidget],
        active_suite_id: str,
        active_changed: Signal | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._pages = pages
        self._stack = QStackedWidget(self)
        self._index: dict[str, int] = {}
        for suite_id, page in pages.items():
            self._index[suite_id] = self._stack.addWidget(page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._stack)
        if active_changed is not None:
            active_changed.connect(self.show_suite)
        self.show_suite(active_suite_id)

    def show_suite(self, suite_id: str) -> None:
        if suite_id in self._index:
            self._stack.setCurrentIndex(self._index[suite_id])

    def page_for(self, suite_id: str) -> QWidget:
        return self._pages[suite_id]

    @property
    def current_page(self) -> QWidget:
        return self._stack.currentWidget()

    # Forwarded to the visible page. The shell calls these only while this Test page is active.
    def run_selected(self) -> None:
        target = getattr(self.current_page, "run_selected", None)
        if callable(target):
            target()

    def cancel_run(self) -> None:
        target = getattr(self.current_page, "cancel_run", None)
        if callable(target):
            target()

    def set_search_query(self, query: str) -> None:
        target = getattr(self.current_page, "set_search_query", None)
        if callable(target):
            target(query)

