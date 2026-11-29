"""Generic overview page used by demo modules; custom modules can supply their own widget."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from app.models import ModuleDefinition, NavigationEntry
from app.shell.widgets import IconLabel
from app.theme.tokens import METRICS


class InfoCard(QFrame):
    def __init__(self, icon: str, title: str, description: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("infoCard")
        self.setMinimumHeight(112)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.search_text = f"{title} {description}".casefold()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        icon_label = IconLabel(icon, 20, self)
        icon_label.setObjectName("cardIcon")
        heading = QLabel(title, self)
        heading.setObjectName("cardTitle")
        heading.setWordWrap(True)
        details = QLabel(description, self)
        details.setObjectName("cardDescription")
        details.setWordWrap(True)
        layout.addWidget(icon_label)
        layout.addWidget(heading)
        layout.addWidget(details)
        layout.addStretch(1)


class ModulePage(QWidget):
    def __init__(self, module: ModuleDefinition, entry: NavigationEntry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._cards: list[InfoCard] = []

        canvas = QWidget()
        canvas.setObjectName("pageCanvas")
        content = QVBoxLayout(canvas)
        content.setContentsMargins(METRICS.content_padding, 28, METRICS.content_padding, METRICS.content_padding)
        content.setSpacing(0)
        content.addLayout(self._header(module, entry))
        content.addSpacing(28)
        content.addLayout(self._cards_grid(module, entry))

        self._empty = QLabel("No items match your search.", canvas)
        self._empty.setObjectName("emptyState")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.hide()
        content.addSpacing(16)
        content.addWidget(self._empty)
        content.addStretch(1)

        scroll = QScrollArea(self)
        scroll.setObjectName("contentScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(canvas)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def set_search_query(self, query: str) -> None:
        needle = query.strip().casefold()
        visible = 0
        for card in self._cards:
            is_visible = not needle or needle in card.search_text
            card.setVisible(is_visible)
            visible += int(is_visible)
        self._empty.setVisible(bool(needle) and visible == 0)

    def _header(self, module: ModuleDefinition, entry: NavigationEntry) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(16)
        icon = IconLabel(module.icon, 40, self)
        icon.setObjectName("pageIcon")

        text = QVBoxLayout()
        text.setSpacing(4)
        eyebrow = QLabel(module.label.upper(), self)
        eyebrow.setObjectName("pageEyebrow")
        title = QLabel(entry.label, self)
        title.setObjectName("pageTitle")
        description = QLabel(entry.description or f"{entry.label} in {module.label}.", self)
        description.setObjectName("pageDescription")
        description.setWordWrap(True)
        text.addWidget(eyebrow)
        text.addWidget(title)
        text.addWidget(description)

        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(text, 1)
        return row

    def _cards_grid(self, module: ModuleDefinition, entry: NavigationEntry) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        samples = (
            ("star", "Start with the essentials", f"Keep the key {entry.label.lower()} details easy to find."),
            ("flow", "Bring your workflow together", f"Use {module.label} as a home for related tools."),
            ("play", "Make the next step clear", "Add focused actions when the workflow is ready."),
            ("info", "Extend this space", "Registered modules can supply a custom page factory."),
        )
        for index, (icon, title, description) in enumerate(samples):
            card = InfoCard(icon, title, description, self)
            self._cards.append(card)
            grid.addWidget(card, index // 2, index % 2)
        return grid
