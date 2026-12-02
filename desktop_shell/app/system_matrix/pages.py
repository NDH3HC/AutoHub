"""System Matrix page: open a CR workbook, read its embedded System Matrix off the UI thread, and show the result.

UI only. Reading, detection and parsing are done by app.core.system_matrix; this file never touches Excel.
"""

from __future__ import annotations

from pathlib import Path

from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.security.credential_store import CredentialStoreError
from app.core.security.excel_password_provider import ConfiguredPasswordProvider
from app.core.system_matrix.errors import SystemMatrixError
from app.core.system_matrix.models import SystemMatrixWorkbook
from app.core.system_matrix.reader import read_system_matrix
from app.core.system_matrix.variant_view import VariantView, build_variant_view
from app.jobs.office_job import OfficeJobContext, OfficeJobFailure, OfficeJobRunner
from app.settings.privacy.credentials import build_excel_password_store

_OPTION_PLACEHOLDER = "-"
_UNRESOLVED_PLACEHOLDER = "-"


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


def _item(text: str, alignment: Qt.AlignmentFlag) -> QTableWidgetItem:
    cell = QTableWidgetItem(text)
    cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    cell.setTextAlignment(alignment | Qt.AlignmentFlag.AlignVCenter)
    return cell


def _section_haystack(value, part_number: str) -> str:
    """Searchable text of one section value: code, name, selected value(s), aux code and the part number."""
    parts = [
        value.section_code or "",
        value.section_name,
        value.selected_value or "",
        " ".join(value.selected_values),
        value.auxiliary_code or "",
        part_number,
    ]
    return " ".join(parts).casefold()


def _saved_passwords() -> tuple[str, ...]:
    """Saved Excel passwords in order; none when Windows Credential Manager is unavailable."""
    try:
        return ConfiguredPasswordProvider(build_excel_password_store()).get_password_candidates()
    except (CredentialStoreError, ImportError):
        return ()


def _read_operation(path: Path) -> Callable[[OfficeJobContext], SystemMatrixWorkbook]:
    """Runs on a pool thread. Returns the parsed System Matrix and converts reader errors to user-safe failures."""

    def operation(ctx: OfficeJobContext) -> SystemMatrixWorkbook:
        ctx.check_cancelled()
        try:
            return read_system_matrix(path, _saved_passwords())
        except SystemMatrixError as error:
            raise OfficeJobFailure(str(error)) from error

    return operation


class SystemMatrixSession(QObject):
    """The System Matrix read on this page; `loaded` tells the table to refresh."""

    loaded = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.workbook: SystemMatrixWorkbook | None = None

    def apply(self, workbook: SystemMatrixWorkbook) -> None:
        self.workbook = workbook
        self.loaded.emit()


class SystemMatrixPage(QWidget):
    """Open a CR workbook, show its System Matrix table and ECUID summary, with inline progress."""

    def __init__(self, session: SystemMatrixSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._session = session
        self._runner = OfficeJobRunner(self)
        self._runner.started.connect(self._on_read_started)
        self._runner.stageChanged.connect(self._on_read_stage)
        self._runner.finished.connect(self._on_read_finished_state)
        self._runner.succeeded.connect(self._on_read_finished)
        self._runner.failed.connect(self._on_read_failed)
        self._query = ""

        self._status = _label("No CR workbook loaded. Choose a CR workbook to read its System Matrix.", "pageDescription", self)
        self._progress = QProgressBar(self)
        self._progress.setObjectName("suiteProgress")
        self._progress.setRange(0, 0)
        self._progress.hide()
        self._open = _button("Open CR workbook", "primaryButton", self)
        self._open.clicked.connect(self._choose_file)

        self._search = QLineEdit(self)
        self._search.setObjectName("settingsSearch")
        self._search.setPlaceholderText("Search category, description, part number ...")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._on_search)

        self._variant_picker = QComboBox(self)
        self._variant_picker.setObjectName("settingsSearch")
        self._variant_picker.currentIndexChanged.connect(self._on_variant_changed)
        self._selected_header = _label("", "pageTitle", self)
        self._general = QTableWidget(0, 2, self)
        self._general.setObjectName("resultRows")
        self._general.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._general.verticalHeader().setVisible(False)
        self._general.setHorizontalHeaderLabels(["General Information", "Value"])
        self._general.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._section_table = QTableWidget(0, 4, self)
        self._section_table.setObjectName("resultRows")
        self._section_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._section_table.verticalHeader().setVisible(False)
        self._section_table.setHorizontalHeaderLabels(["Code", "Information", "Selected value", "Aux"])
        self._section_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._summary = _label("", "cardDescription", self)
        self._table = QTableWidget(0, 0, self)
        self._table.setObjectName("resultRows")
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        self._table.horizontalHeader().setStretchLastSection(False)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        layout.addWidget(_label("SYSTEM MATRIX", "pageEyebrow", self))
        layout.addWidget(_label("Overview", "pageTitle", self))
        layout.addWidget(self._status)
        layout.addWidget(self._progress)
        layout.addWidget(self._open, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._search)
        layout.addWidget(self._variant_picker)
        layout.addWidget(self._selected_header)
        layout.addWidget(self._general)
        layout.addWidget(self._section_table, 1)
        layout.addWidget(self._summary)
        layout.addWidget(self._table, 1)

        session.loaded.connect(self._refresh)
        self._refresh()

    # --- loading ---------------------------------------------------------------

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

    def _on_read_finished(self, workbook: SystemMatrixWorkbook) -> None:
        self._status.setText(f"Loaded {workbook.cr_name}")
        self._session.apply(workbook)

    def _on_read_failed(self, error: object) -> None:
        self._status.setText(str(error))

    # --- table -----------------------------------------------------------------

    def _on_search(self, text: str) -> None:
        self._query = text
        self._refresh()

    def _visible_items(self) -> list:
        workbook = self._session.workbook
        if workbook is None:
            return []
        terms = [term for term in self._query.casefold().split() if term]
        rows = []
        for item in workbook.items:
            haystack = " ".join([item.category, item.description, item.option or ""]).casefold()
            if all(term in haystack for term in terms):
                rows.append(item)
        return rows

    def _on_variant_changed(self, _index: int) -> None:
        self._refresh_variant_view()

    def _refresh_variant_view(self) -> None:
        """Show the selected variant: its General Information and every section's value for that variant."""
        workbook = self._session.workbook
        index = self._variant_picker.currentIndex()
        if workbook is None or not 0 <= index < len(workbook.variants):
            self._selected_header.setText("")
            self._general.setRowCount(0)
            self._section_table.setRowCount(0)
            return
        view: VariantView = build_variant_view(workbook, index)
        self._selected_header.setText(f"Selected variant: {view.part_number}")

        self._general.setRowCount(len(view.general))
        for r, field in enumerate(view.general):
            self._general.setItem(r, 0, _item(field.label, Qt.AlignmentFlag.AlignLeft))
            self._general.setItem(r, 1, _item(field.value or _UNRESOLVED_PLACEHOLDER, Qt.AlignmentFlag.AlignLeft))

        terms = [term for term in self._query.casefold().split() if term]
        rows = [
            value
            for value in view.sections
            if all(term in _section_haystack(value, view.part_number) for term in terms)
        ]
        self._section_table.setRowCount(len(rows))
        for r, value in enumerate(rows):
            cells = [
                (value.section_code or _UNRESOLVED_PLACEHOLDER, Qt.AlignmentFlag.AlignCenter),
                (value.section_name, Qt.AlignmentFlag.AlignLeft),
                (self._selected_text(value), Qt.AlignmentFlag.AlignLeft),
                (value.auxiliary_code or _UNRESOLVED_PLACEHOLDER, Qt.AlignmentFlag.AlignCenter),
            ]
            for c, (text, align) in enumerate(cells):
                self._section_table.setItem(r, c, _item(text, align))

    @staticmethod
    def _selected_text(value) -> str:
        if value.selected_value is not None:
            return value.selected_value
        if value.selected_values:
            return " / ".join(value.selected_values)
        return _UNRESOLVED_PLACEHOLDER

    def _refresh(self, *_args: object) -> None:
        workbook = self._session.workbook
        if workbook is None:
            self._table.setRowCount(0)
            self._table.setColumnCount(0)
            self._summary.setText("")
            self._section_table.setRowCount(0)
            self._general.setRowCount(0)
            self._selected_header.setText("")
            self._variant_picker.clear()
            return
        self._variant_picker.blockSignals(True)
        self._variant_picker.clear()
        self._variant_picker.addItems([variant.part_number for variant in workbook.variants])
        self._variant_picker.blockSignals(False)
        self._refresh_variant_view()
        option_available = any(item.option is not None for item in workbook.items)
        headers = ["Category", "Item / Specification"]
        if option_available:
            headers.append("Option")
        headers.extend(variant.part_number for variant in workbook.variants)
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)

        rows = self._visible_items()
        self._table.setRowCount(len(rows))
        for r, item in enumerate(rows):
            cells = [item.category, item.description]
            if option_available:
                cells.append(item.option or _OPTION_PLACEHOLDER)
            cells.extend(item.marks)
            for c, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                cell.setTextAlignment(
                    (Qt.AlignmentFlag.AlignLeft if c < 2 else Qt.AlignmentFlag.AlignCenter) | Qt.AlignmentFlag.AlignVCenter
                )
                self._table.setItem(r, c, cell)

        self._summary.setText(
            f"Showing {len(rows)} of {len(workbook.items)} matrix items · {len(workbook.variants)} variants"
            + ("" if option_available else " · Option not available for this workbook")
        )
