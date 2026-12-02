"""Test module Overview: Project Data status and navigation cards. UI only; no handler work happens here."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.models import ModuleDefinition, NavigationEntry
from app.shell.widgets import IconLabel
from app.theme.tokens import METRICS

if TYPE_CHECKING:
    from app.ecu_info.pages import EcuInfoSession
    from app.hw_info.pages import HwInfoSession
    from app.kom_info.pages import KoMInfoSession
    from app.mastersheet.view_model import MasterSheetViewModel
    from app.system_matrix.pages import SystemMatrixSession


def _card() -> QFrame:
    frame = QFrame()
    frame.setObjectName("infoCard")
    frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return frame


def _label(text: str, name: str, parent: QWidget | None = None) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _header(eyebrow: str, title: str, description: str, icon: str, parent: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(16)
    icon_label = IconLabel(icon, 40, parent)
    icon_label.setObjectName("pageIcon")
    text = QVBoxLayout()
    text.setSpacing(4)
    text.addWidget(_label(eyebrow, "pageEyebrow", parent))
    text.addWidget(_label(title, "pageTitle", parent))
    text.addWidget(_label(description, "pageDescription", parent))
    row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
    row.addLayout(text, 1)
    return row


def _page_shell(content: QWidget, parent: QWidget) -> None:
    scroll = QScrollArea(parent)
    scroll.setObjectName("contentScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidget(content)
    outer = QVBoxLayout(parent)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.addWidget(scroll)


def _body(parent: QWidget) -> tuple[QWidget, QVBoxLayout]:
    body = QWidget()
    body.setObjectName("pageCanvas")
    layout = QVBoxLayout(body)
    layout.setContentsMargins(METRICS.content_padding, 28, METRICS.content_padding, METRICS.content_padding)
    layout.setSpacing(16)
    return body, layout


_CARD_MIN_WIDTH = 280
_CARD_GAP = 14
_MAX_CARD_COLUMNS = 3


class SuiteCardGrid(QWidget):
    """Lays out cards in equal columns up to `max_columns`; re-lays out only when the column count changes."""

    def __init__(self, cards: list[QWidget], parent: QWidget | None = None, max_columns: int = _MAX_CARD_COLUMNS) -> None:
        super().__init__(parent)
        self._cards = cards
        self._max_columns = max_columns
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(_CARD_GAP)
        self._grid.setVerticalSpacing(_CARD_GAP)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._relayout(self._column_count(self.width()))

    @property
    def columns(self) -> int:
        return self._columns

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        columns = self._column_count(event.size().width())
        if columns != self._columns:
            self._relayout(columns)

    def _column_count(self, width: int) -> int:
        if width <= 0:
            return 1
        return max(1, min(self._max_columns, width // (_CARD_MIN_WIDTH + _CARD_GAP)))

    def _relayout(self, columns: int) -> None:
        self._columns = columns
        while self._grid.count():
            self._grid.takeAt(0)
        for column in range(self._max_columns):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)
        for index, card in enumerate(self._cards):
            self._grid.addWidget(card, index // columns, index % columns)
        for column in range(self._max_columns):
            self._grid.setColumnMinimumWidth(column, _CARD_MIN_WIDTH if column < columns else 0)


_OVERVIEW_MAX_COLUMNS = 2
_OVERVIEW_MAX_WIDTH = 1200
_PROJECT_DATA_CARDS: tuple[tuple[str, str, str, str], ...] = (
    ("ecu_info", "ECU Info", "Read ECU settings, variants and events", "device"),
    ("system_matrix", "System Matrix", "Review project variants and ECU ID matrix", "list"),
    ("hw_info", "HW Info", "Inspect hardware identifiers and source information", "list"),
    ("kom_info", "KoM Info", "Review KoM project and specification data", "list"),
    ("mastersheet", "MasterSheet", "Open, edit and safely save MasterSheet data", "list"),
)


@dataclass(frozen=True, slots=True)
class ProjectSessions:
    """References to the child-page sessions the Overview reads. Holds no parsed data of its own."""

    ecu: EcuInfoSession
    system_matrix: SystemMatrixSession
    hw_info: HwInfoSession
    kom_info: KoMInfoSession
    mastersheet: MasterSheetViewModel

    def status_inputs(self) -> dict[str, object]:
        return {
            "ecu": self.ecu,
            "system_matrix": self.system_matrix,
            "hw_info": self.hw_info,
            "kom_info": self.kom_info,
            "mastersheet": self.mastersheet,
        }


def _project_status(
    ecu: EcuInfoSession,
    system_matrix: SystemMatrixSession,
    hw_info: HwInfoSession,
    kom_info: KoMInfoSession,
    mastersheet: MasterSheetViewModel,
) -> tuple[tuple[str, str], ...]:
    """Reads in-memory session state only; never reparses a file or starts a job."""
    mastersheet_status = (
        "Modified" if mastersheet.has_unsaved_changes else "Loaded" if mastersheet.is_loaded else "Not loaded"
    )
    return (
        ("ECU Info", "Loaded" if ecu.sheet is not None else "Not loaded"),
        ("System Matrix", "Loaded" if system_matrix.workbook is not None else "Not loaded"),
        ("HW Info", "Loaded" if hw_info.dataset is not None else "Not loaded"),
        ("KoM Info", "Loaded" if kom_info.result is not None else "Not loaded"),
        ("MasterSheet", mastersheet_status),
    )


class _NavCard(QFrame):
    """Whole-card click target that opens one existing child page. Not a second page layer."""

    def __init__(self, key: str, title: str, description: str, icon: str, navigate: Callable[[str], None], parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("infoCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"Open {title}")
        self._key = key
        self._navigate = navigate

        row = QHBoxLayout(self)
        row.setContentsMargins(16, 16, 16, 16)
        row.setSpacing(12)
        icon_label = IconLabel(icon, METRICS.navigation_icon_size + 8, self)
        icon_label.setObjectName("pageIcon")
        row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(_label(title, "cardTitle", self))
        text.addWidget(_label(description, "cardDescription", self))
        row.addLayout(text, 1)

    @property
    def navigation_key(self) -> str:
        return self._key

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._navigate(self._key)
        super().mouseReleaseEvent(event)


class OverviewPage(QWidget):
    """Test Overview: Project Data status and navigation cards only. Handler verification runs through automated tests."""

    def __init__(
        self,
        module_key: str,
        navigate: Callable[[str, str], None],
        status: Callable[[], tuple[tuple[str, str], ...]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._status_source = status or (lambda: ())
        self._status_labels: dict[str, QLabel] = {}
        body, layout = _body(self)
        body.setMaximumWidth(_OVERVIEW_MAX_WIDTH)
        layout.addLayout(_header("TEST", "Overview", "Project data workspace", "test", body))
        layout.addWidget(self._status_card(body))
        layout.addWidget(self._section("Project Data", body))
        layout.addWidget(self._project_grid(module_key, navigate, body))
        layout.addStretch(1)
        _page_shell(body, self)
        self.refresh_status()

    def showEvent(self, event) -> None:  # noqa: ANN001
        super().showEvent(event)
        self.refresh_status()

    def _status_card(self, parent: QWidget) -> QFrame:
        card = _card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(6)
        for name, _status in self._status_source():
            line = _label("", "cardDescription", card)
            self._status_labels[name] = line
            layout.addWidget(line)
        return card

    def refresh_status(self) -> None:
        for name, status in self._status_source():
            label = self._status_labels.get(name)
            if label is not None:
                label.setText(f"{name}:  {status}")

    @staticmethod
    def _section(text: str, parent: QWidget) -> QLabel:
        return _label(text, "sectionTitle", parent)

    @staticmethod
    def _project_grid(module_key: str, navigate: Callable[[str, str], None], parent: QWidget) -> QWidget:
        cards = [
            _NavCard(key, title, description, icon, lambda k: navigate(module_key, k), parent)
            for key, title, description, icon in _PROJECT_DATA_CARDS
        ]
        return SuiteCardGrid(cards, parent, max_columns=_OVERVIEW_MAX_COLUMNS)


def build_test_pages(
    module: ModuleDefinition,
    entry: NavigationEntry,
    navigate: Callable[[str, str], None],
    project: ProjectSessions | None = None,
) -> QWidget:
    """Page factory for the Test module fallback: only Overview remains outside the Project Data routes."""
    status = (lambda: _project_status(**project.status_inputs())) if project is not None else None
    return OverviewPage(module.key, navigate, status)
