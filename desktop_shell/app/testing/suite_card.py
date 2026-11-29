"""Shared Test > Overview card for one suite. Uses the same Teams-style object names as the rest of the shell."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from app.testing.suite_registry import SuiteDefinition


class SuiteCard(QFrame):
    """One suite's summary. The Open Suite action is the only interactive part."""

    def __init__(
        self,
        suite: SuiteDefinition,
        open_suite: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("infoCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._suite_id = suite.id

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(_label(suite.title, "cardTitle", self))
        layout.addWidget(_label(suite.description, "cardDescription", self))
        layout.addWidget(_label(f"Engine: {suite.engine_description}", "cardDescription", self))

        self.open_button = QPushButton("Open Suite", self)
        self.open_button.setObjectName("primaryButton")
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.clicked.connect(lambda: open_suite(suite.id))
        layout.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignLeft)

    @property
    def suite_id(self) -> str:
        return self._suite_id


def _label(text: str, name: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label
