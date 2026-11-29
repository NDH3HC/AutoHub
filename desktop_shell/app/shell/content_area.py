"""Content host that shows one page per module view and forwards search queries."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from app.models import ModuleDefinition, NavigationEntry
from app.modules.pages import ModulePage


class ContentArea(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("contentArea")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._pages: dict[tuple[str, str], QWidget] = {}
        self._search_query = ""
        self._stack = QStackedWidget(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._stack)

    def show_selection(self, module: ModuleDefinition, entry: NavigationEntry) -> None:
        key = (module.key, entry.key)
        page = self._pages.get(key)
        if page is None:
            page = module.page_factory(module, entry) if module.page_factory else ModulePage(module, entry)
            self._pages[key] = page
            self._stack.addWidget(page)
        self._stack.setCurrentWidget(page)
        self._notify_search(page)

    def current_page(self) -> QWidget | None:
        return self._stack.currentWidget()

    def set_search_query(self, query: str) -> None:
        self._search_query = query
        self._notify_search(self._stack.currentWidget())

    def _notify_search(self, page: QWidget | None) -> None:
        set_search_query = getattr(page, "set_search_query", None)
        if callable(set_search_query):
            set_search_query(self._search_query)
