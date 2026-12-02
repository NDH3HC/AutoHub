"""ECU Info module pages: open a CR workbook, browse events and variants, search, filter and copy.

UI only. Reading and shaping the data is done by app.core.ecu_info; this file never touches Excel.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication, QResizeEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.ecu_info.errors import EcuInfoError
from app.core.ecu_info.models import EcuGroup, EcuInfoSheet
from app.core.ecu_info.query import COLUMNS, VariantRow, events, filter_rows, flatten, part_numbers, to_tsv
from app.core.ecu_info.reader import read_ecu_info_sheet
from app.core.security.credential_store import CredentialStoreError
from app.core.security.excel_password_provider import ConfiguredPasswordProvider
from app.jobs.office_job import OfficeJobContext, OfficeJobFailure, OfficeJobRunner
from app.settings.privacy.credentials import build_excel_password_store

_ALL_EVENTS = "All events"
_WIDE_COLUMNS = frozenset({"Event", "ECU label", "Part number", "Calibration ID", "Diagnosis ID"})
_LEFT_COLUMNS = frozenset({"Event", "ECU label", "Part number", "Calibration ID", "Diagnosis ID"})
_COMPACT_WIDTHS = {"MP": 56, "Destination": 140, "Boot SK1": 96, "Boot SK2": 96, "Boot SK3": 96, "Excel row": 96}


def _label(text: str, name: str, parent: QWidget | None = None) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _button(text: str, name: str, parent: QWidget | None = None) -> QPushButton:
    button = QPushButton(text, parent)
    button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _status(value: str) -> str:
    """Status property for ACTIVE/INACTIVE values; other values stay plain."""
    text = value.strip().upper()
    if text == "ACTIVE":
        return "active"
    if text == "INACTIVE":
        return "inactive"
    return ""


def _saved_passwords() -> tuple[str, ...]:
    """Saved Excel passwords in order; none when Windows Credential Manager is unavailable."""
    try:
        return ConfiguredPasswordProvider(build_excel_password_store()).get_password_candidates()
    except (CredentialStoreError, ImportError):
        return ()


def _fact(label: str, value: str, parent: QWidget) -> QFrame:
    card = QFrame(parent)
    card.setObjectName("infoCard")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 12, 16, 12)
    layout.setSpacing(4)
    layout.addWidget(_label(label, "cardDescription", card))
    layout.addWidget(_label(value or "-", "cardTitle", card))
    return card


class EcuInfoSession(QObject):
    """The sheet opened on the Overview page; every page reads it, and `loaded` tells them to refresh."""

    loaded = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.sheet: EcuInfoSheet | None = None
        self.rows: tuple[VariantRow, ...] = ()

    def load(self, path: Path, candidates: tuple[str, ...] | None = None) -> None:
        sheet = read_ecu_info_sheet(path, _saved_passwords() if candidates is None else candidates)
        self.apply(sheet)

    def apply(self, sheet: EcuInfoSheet) -> None:
        self.sheet = sheet
        self.rows = flatten(sheet)
        self.loaded.emit()


def _read_operation(path: Path) -> Callable[[OfficeJobContext], EcuInfoSheet]:
    """Runs on a pool thread. Returns the parsed sheet and converts reader errors to user-safe failures."""

    def operation(ctx: OfficeJobContext) -> EcuInfoSheet:
        ctx.check_cancelled()
        try:
            return read_ecu_info_sheet(path, _saved_passwords())
        except EcuInfoError as error:
            raise OfficeJobFailure(str(error)) from error

    return operation


class OverviewPage(QWidget):
    """Choose a CR workbook, then show its header facts and counts."""

    def __init__(self, session: EcuInfoSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._session = session
        self._runner = OfficeJobRunner(self)
        self._runner.started.connect(self._on_read_started)
        self._runner.stageChanged.connect(self._on_read_stage)
        self._runner.finished.connect(self._on_read_finished_state)
        self._runner.succeeded.connect(self._on_read_finished)
        self._runner.failed.connect(self._on_read_failed)

        self._status = _label("No CR workbook loaded. Choose a CR workbook to read its ECU Info Sheet.", "pageDescription", self)
        self._progress = QProgressBar(self)
        self._progress.setObjectName("suiteProgress")
        self._progress.setRange(0, 0)
        self._progress.hide()
        self._open = _button("Open CR workbook", "primaryButton", self)
        self._open.clicked.connect(self._choose_file)
        self._facts = QHBoxLayout()
        self._facts.setSpacing(12)
        self._facts_host = QWidget(self)
        self._facts_host.setLayout(self._facts)
        self._facts_host.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(16)
        layout.addWidget(_label("ECU INFO", "pageEyebrow", self))
        layout.addWidget(_label("Overview", "pageTitle", self))
        layout.addWidget(self._status)
        layout.addWidget(self._progress)
        layout.addWidget(self._open, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._facts_host)

    @property
    def is_busy(self) -> bool:
        return self._runner.is_busy

    def _choose_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Select CR workbook", "", "CR workbooks (*.xlsx *.xlsm)")
        if not filename or self.is_busy:
            return
        self._runner.start(
            _read_operation(Path(filename)),
            stage="Reading CR workbook...",
            failure_message="The CR workbook could not be read.",
        )

    def _on_read_stage(self, text: str) -> None:
        self._status.setText(text)

    def _on_read_started(self, stage: str) -> None:
        self._status.setText(stage)
        self._progress.setVisible(True)
        self._open.setEnabled(False)

    def _on_read_finished_state(self) -> None:
        self._progress.setVisible(False)
        self._open.setEnabled(True)

    def _on_read_finished(self, sheet: EcuInfoSheet) -> None:
        self._session.apply(sheet)
        self._status.setText(f"Loaded {sheet.source_name}")
        self._render_facts(sheet)

    def _on_read_failed(self, error: object) -> None:
        self._status.setText(str(error))

    def load(self, path: Path, candidates: tuple[str, ...] | None = None) -> bool:
        try:
            self._session.load(path, candidates)
        except EcuInfoError as error:
            self._status.setText(str(error))
            return False
        sheet = self._session.sheet
        assert sheet is not None
        self._status.setText(f"Loaded {sheet.source_name}")
        self._render_facts(sheet)
        return True

    def _render_facts(self, sheet: EcuInfoSheet) -> None:
        while self._facts.count():
            item = self._facts.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for label, value in (
            ("MY", sheet.my),
            ("Project", sheet.project),
            ("Engine family", sheet.engine_family),
            ("ECU groups", str(len(sheet.groups))),
            ("Variants", str(sheet.variant_count)),
        ):
            self._facts.addWidget(_fact(label, value, self._facts_host))
        self._facts_host.show()


class _EcuDetails(QFrame):
    """ECU-level attributes of the visible groups as a compact label/value grid that reflows with the width."""

    _MIN_CELL_WIDTH = 150
    _MAX_COLUMNS = 6

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("infoCard")
        self._groups: tuple[EcuGroup, ...] = ()
        self._cells: list[tuple[QWidget, bool]] = []
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(16, 12, 16, 12)
        self._grid.setHorizontalSpacing(16)
        self._grid.setVerticalSpacing(10)

    def set_groups(self, groups: tuple[EcuGroup, ...]) -> None:
        self._groups = groups
        self._rebuild()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        columns = max(1, min(self._MAX_COLUMNS, self.width() // self._MIN_CELL_WIDTH))
        if columns != self._columns:
            self._layout_cells(columns)

    def _rebuild(self) -> None:
        for widget, _is_heading in self._cells:
            widget.deleteLater()
        self._cells = []
        self.setVisible(bool(self._groups))
        for group in self._groups:
            self._cells.append((_label(f"{group.mp or group.event}", "cardTitle", self), True))
            for attribute in group.attributes:
                cell = QWidget(self)
                cell_layout = QVBoxLayout(cell)
                cell_layout.setContentsMargins(0, 0, 0, 0)
                cell_layout.setSpacing(2)
                name = _label(attribute.label, "cardDescription", cell)
                value = _label(attribute.value or "-", "ecuValue", cell)
                value.setProperty("status", _status(attribute.value))
                cell_layout.addWidget(name)
                cell_layout.addWidget(value)
                self._cells.append((cell, False))
        self._columns = 0
        self._layout_cells(max(1, min(self._MAX_COLUMNS, self.width() // self._MIN_CELL_WIDTH)))

    def _layout_cells(self, columns: int) -> None:
        while self._grid.count():
            self._grid.takeAt(0)
        self._columns = columns
        row, col = 0, 0
        for widget, is_heading in self._cells:
            if is_heading:
                if col:
                    row, col = row + 1, 0
                self._grid.addWidget(widget, row, 0, 1, columns)
                row, col = row + 1, 0
                continue
            self._grid.addWidget(widget, row, col)
            col += 1
            if col == columns:
                row, col = row + 1, 0


class ResultsPage(QWidget):
    """Filterable table of variants with search and copy, backed by the shared session."""

    def __init__(self, session: EcuInfoSession, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._session = session
        self._query = ""
        session.loaded.connect(self.reload)

        self._event = QComboBox(self)
        self._event.setObjectName("themeSelector")
        self._event.setCursor(Qt.CursorShape.PointingHandCursor)
        self._event.currentIndexChanged.connect(self._refresh)

        self._search = QLineEdit(self)
        self._search.setObjectName("settingsSearch")
        self._search.setPlaceholderText("Search part number, calibration ID, diagnosis ID ...")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._on_search_text)

        self._copy_table = _button("Copy table", "secondaryButton", self)
        self._copy_part = _button("Copy part numbers", "secondaryButton", self)
        self._copy_table.clicked.connect(self._copy_visible_table)
        self._copy_part.clicked.connect(self._copy_visible_part_numbers)

        self._table = QTableWidget(0, len(COLUMNS), self)
        self._table.setObjectName("resultRows")
        self._table.setHorizontalHeaderLabels(list(COLUMNS))
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setStretchLastSection(False)
        for index, name in enumerate(COLUMNS):
            if name in _WIDE_COLUMNS:
                header.setSectionResizeMode(index, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(index, QHeaderView.ResizeMode.Fixed)
                self._table.setColumnWidth(index, _COMPACT_WIDTHS.get(name, 96))
        self._table.setTextElideMode(Qt.TextElideMode.ElideRight)

        self._summary = _label("", "cardDescription", self)
        self._empty = _label("No variants match the current search and filter.", "emptyState", self)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.hide()

        self._attributes = _EcuDetails(self)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        toolbar.addWidget(self._event)
        toolbar.addWidget(self._search, 1)
        toolbar.addWidget(self._copy_part)
        toolbar.addWidget(self._copy_table)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        layout.addWidget(_label("ECU INFO", "pageEyebrow", self))
        layout.addWidget(_label(title, "pageTitle", self))
        layout.addLayout(toolbar)
        layout.addWidget(self._summary)
        layout.addWidget(self._attributes)
        layout.addWidget(self._table, 1)
        layout.addWidget(self._empty)

        self.reload()

    def reload(self) -> None:
        """Repopulate the event filter and the table from the session."""
        sheet = self._session.sheet
        current = self._event.currentText()
        self._event.blockSignals(True)
        self._event.clear()
        self._event.addItem(_ALL_EVENTS)
        if sheet is not None:
            for name in events(sheet):
                self._event.addItem(name)
        index = self._event.findText(current)
        self._event.setCurrentIndex(index if index >= 0 else 0)
        self._event.blockSignals(False)
        self._refresh()

    def set_search_query(self, query: str) -> None:
        """Global shell search also narrows this table."""
        self._query = query
        self._refresh()

    def _on_search_text(self, text: str) -> None:
        self._query = text
        self._refresh()

    def visible_rows(self) -> tuple[VariantRow, ...]:
        event = None if self._event.currentIndex() <= 0 else self._event.currentText()
        return filter_rows(self._session.rows, event=event, query=self._query)

    def _refresh(self, *_args: object) -> None:
        rows = self.visible_rows()
        self._attributes.set_groups(self._visible_groups())
        self._table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(row.cells()):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                name = COLUMNS[c]
                align = Qt.AlignmentFlag.AlignLeft if name in _LEFT_COLUMNS else Qt.AlignmentFlag.AlignCenter
                item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(r, c, item)
        total = len(self._session.rows)
        self._summary.setText(f"Showing {len(rows)} of {total} variants" if total else "No CR workbook loaded.")
        self._empty.setVisible(total > 0 and not rows)
        self._table.setVisible(not (total > 0 and not rows))

    def _visible_groups(self) -> tuple[EcuGroup, ...]:
        """Groups of the sheet that match the current event filter."""
        sheet = self._session.sheet
        if sheet is None:
            return ()
        event = None if self._event.currentIndex() <= 0 else self._event.currentText()
        return tuple(group for group in sheet.groups if event is None or group.event == event)

    def _copy_visible_table(self) -> None:
        QGuiApplication.clipboard().setText(to_tsv(self.visible_rows()))

    def _copy_visible_part_numbers(self) -> None:
        QGuiApplication.clipboard().setText(part_numbers(self.visible_rows()))


