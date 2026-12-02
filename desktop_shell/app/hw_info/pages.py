"""HW Info page: open an Excel or email source off the UI thread, then show the summary and the mapping table.

UI only. Reading, merging and filtering live in app.core.hw_info; this file never parses.
"""

from __future__ import annotations

from pathlib import Path

from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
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

from app.core.hw_info import view as V
from app.core.hw_info.dataset import build_dataset
from app.core.hw_info.email_parser import read_email_hw_info
from app.core.hw_info.errors import HwInfoReadError
from app.core.hw_info.excel_reader import read_excel_hw_info
from app.core.hw_info.models import HwInfoDataset, HwInfoSourceType
from app.core.security.excel_password_provider import ConfiguredPasswordProvider
from app.core.security.credential_store import CredentialStoreError
from app.jobs.office_job import OfficeJobContext, OfficeJobFailure, OfficeJobRunner
from app.settings.privacy.credentials import build_excel_password_store

_EXCEL_SUFFIXES = (".xlsx", ".xlsm")
_EMAIL_SUFFIXES = (".eml", ".msg")
_FILE_FILTER = "HW sources (*.xlsx *.xlsm *.eml *.msg)"
_COLUMNS = ("Honda Part Number", "S Number", "B Number", "Market", "MP", "Source")
_MIN_SECTION_WIDTH = 56
_CELL_PADDING = 24
_COLUMN_WIDTHS = {1: 128, 2: 150, 3: 150, 4: 60, 5: 84}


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


def _fact(label: str, value: str, parent: QWidget) -> QFrame:
    """Summary card with the same object names and styling as the ECU Info summary cards."""
    card = QFrame(parent)
    card.setObjectName("infoCard")
    card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 12, 16, 12)
    layout.setSpacing(4)
    layout.addWidget(_label(label, "cardDescription", card))
    value_label = _label(value, "cardTitle", card)
    value_label.setWordWrap(False)
    layout.addWidget(value_label)
    return card


def _saved_passwords() -> tuple[str, ...]:
    """Saved workbook passwords in order; none when Windows Credential Manager is unavailable."""
    try:
        return ConfiguredPasswordProvider(build_excel_password_store()).get_password_candidates()
    except (CredentialStoreError, ImportError):
        return ()


def read_source(path: Path) -> HwInfoDataset:
    """Dispatch by file type. Raises HwInfoReadError with a user-facing message."""
    suffix = path.suffix.lower()
    candidates = _saved_passwords()
    if suffix in _EXCEL_SUFFIXES:
        records, warnings = read_excel_hw_info(path, candidates)
        return build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name=path.name, warnings=warnings)
    if suffix in _EMAIL_SUFFIXES:
        dataset = read_email_hw_info(path, candidates)
        warnings = list(dataset.warnings)
        return build_dataset(list(dataset.records), source_type=HwInfoSourceType.EMAIL, source_name=path.name, warnings=warnings)
    raise HwInfoReadError("Unsupported file type. Choose an Excel workbook (.xlsx, .xlsm) or an email (.eml, .msg).")


def _read_operation(path: Path) -> Callable[[OfficeJobContext], HwInfoDataset]:
    """Runs on a pool thread. Returns the dataset and converts reader errors to user-safe failures."""

    def operation(ctx: OfficeJobContext) -> HwInfoDataset:
        ctx.check_cancelled()
        try:
            return read_source(path)
        except HwInfoReadError as error:
            raise OfficeJobFailure(str(error)) from error

    return operation


class HwInfoSession(QObject):
    """The HW source loaded on this page; `loaded` tells the table to refresh."""

    loaded = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.dataset: HwInfoDataset | None = None

    def apply(self, dataset: HwInfoDataset) -> None:
        self.dataset = dataset
        self.loaded.emit()


class HwInfoPage(QWidget):
    """Open one Excel or email source, show the summary, filters, search, and the mapping table."""

    def __init__(self, session: HwInfoSession, parent: QWidget | None = None) -> None:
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

        self._status = _label("No HW source loaded. Open an Excel workbook or an email file.", "pageDescription", self)
        self._source = _label("", "cardDescription", self)
        self._warnings = _label("", "cardDescription", self)
        self._progress = QProgressBar(self)
        self._progress.setObjectName("suiteProgress")
        self._progress.setRange(0, 0)
        self._progress.hide()
        self._open = _button("Open HW source", "primaryButton", self)
        self._open.clicked.connect(self._choose_file)

        self._facts = QHBoxLayout()
        self._facts.setSpacing(12)
        self._facts_host = QWidget(self)
        self._facts_host.setLayout(self._facts)
        self._facts_host.hide()

        self._filter = QComboBox(self)
        self._filter.setObjectName("settingsSearch")
        self._filter.addItems([choice.value for choice in V.HwFilter])
        self._filter.currentIndexChanged.connect(self._refresh)
        self._search = QLineEdit(self)
        self._search.setObjectName("settingsSearch")
        self._search.setPlaceholderText("Search part number, S or B number, market, MP, EU Mark, SS-ID, remark ...")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._on_search)

        self._copy_s = _button("Copy S", "secondaryButton", self)
        self._copy_b = _button("Copy B", "secondaryButton", self)
        self._copy_table = _button("Copy table", "secondaryButton", self)
        self._copy_s.setToolTip("Copy S Numbers")
        self._copy_b.setToolTip("Copy B Numbers")
        self._copy_s.clicked.connect(lambda: self._copy(V.copy_numbers(self._visible(), "s")))
        self._copy_b.clicked.connect(lambda: self._copy(V.copy_numbers(self._visible(), "b")))
        self._copy_table.clicked.connect(lambda: self._copy(V.copy_table(self._visible())))

        self._showing = _label("", "cardDescription", self)
        self._table = QTableWidget(0, len(_COLUMNS), self)
        self._table.setObjectName("resultRows")
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalHeaderLabels(list(_COLUMNS))
        self._table.setWordWrap(False)
        self._table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._configure_columns()

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        toolbar.addWidget(self._filter)
        toolbar.addWidget(self._search, 1)
        toolbar.addWidget(self._copy_s)
        toolbar.addWidget(self._copy_b)
        toolbar.addWidget(self._copy_table)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        layout.addWidget(_label("HW INFO", "pageEyebrow", self))
        layout.addWidget(_label("Overview", "pageTitle", self))
        layout.addWidget(self._status)
        layout.addWidget(self._source)
        layout.addWidget(self._warnings)
        layout.addWidget(self._progress)
        layout.addWidget(self._open, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._facts_host)
        layout.addWidget(_label("HW Information", "pageTitle", self))
        layout.addLayout(toolbar)
        layout.addWidget(self._showing)
        layout.addWidget(self._table, 1)

        session.loaded.connect(self._refresh)
        self._refresh()

    def _configure_columns(self) -> None:
        """Honda takes the spare width; S and B keep their floor; Market is medium; MP and Source stay compact."""
        header = self._table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(_MIN_SECTION_WIDTH)
        for index in (0, 1, 2):
            header.setSectionResizeMode(index, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for index in (4, 5):
            header.setSectionResizeMode(index, QHeaderView.ResizeMode.Fixed)
        for index, width in _COLUMN_WIDTHS.items():
            self._table.setColumnWidth(index, width)

    def _fit_identifier_columns(self) -> None:
        """Widen each identifier column to its widest visible value plus padding, so the font decides the width."""
        metrics = QFontMetrics(self._table.font())
        for index in (0, 1, 2):
            widest = max(
                (metrics.horizontalAdvance(self._table.item(r, index).text()) for r in range(self._table.rowCount())),
                default=0,
            )
            needed = widest + _CELL_PADDING
            if needed > self._table.columnWidth(index):
                self._table.setColumnWidth(index, needed)

    # --- loading ---------------------------------------------------------------

    @property
    def is_busy(self) -> bool:
        return self._runner.is_busy

    def _choose_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Select HW source", "", _FILE_FILTER)
        if not filename or self.is_busy:
            return
        self._runner.start(
            _read_operation(Path(filename)),
            stage=self._reading_message(Path(filename)),
            failure_message="The HW source could not be read.",
        )

    @staticmethod
    def _reading_message(path: Path) -> str:
        return "Reading Excel workbook..." if path.suffix.lower() in _EXCEL_SUFFIXES else "Reading email..."

    def _on_read_stage(self, text: str) -> None:
        self._status.setText(text)

    def _on_read_started(self, stage: str) -> None:
        self._status.setText(stage)
        self._progress.setVisible(True)
        self._open.setEnabled(False)

    def _on_read_finished_state(self) -> None:
        self._progress.setVisible(False)
        self._open.setEnabled(True)

    def _show_warnings(self, warnings: tuple[str, ...]) -> None:
        """A short count with the full list in the tooltip, so valid records stay the focus."""
        count = len(warnings)
        self._warnings.setText(f"{count} source warning{'s' if count != 1 else ''}" if count else "")
        self._warnings.setToolTip("\n".join(warnings))
        self._warnings.setVisible(count > 0)

    def _on_read_finished(self, dataset: HwInfoDataset) -> None:
        self._status.setText(f"Loaded {dataset.source_name}")
        self._session.apply(dataset)

    def _on_read_failed(self, message: object) -> None:
        self._status.setText(str(message))

    # --- table -----------------------------------------------------------------

    def _on_search(self, text: str) -> None:
        self._query = text
        self._refresh()

    def _selected_filter(self) -> V.HwFilter:
        return V.HwFilter(self._filter.currentText())

    def _visible(self) -> tuple:
        dataset = self._session.dataset
        if dataset is None:
            return ()
        return V.filtered_rows(dataset, self._selected_filter(), self._query)

    def _copy(self, text: str) -> None:
        if text:
            QApplication.clipboard().setText(text)

    def _render_summary(self, dataset: HwInfoDataset) -> None:
        while self._facts.count():
            item = self._facts.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        stats = V.summary(dataset)
        cards = (
            ("Records", stats.records, False),
            ("Complete", stats.complete, False),
            ("Missing S", stats.missing_s, stats.missing_s > 0),
            ("Missing B", stats.missing_b, stats.missing_b > 0),
            ("Conflicts", stats.conflicts, stats.conflicts > 0),
        )
        for label, count, attention in cards:
            card = _fact(label, str(count), self._facts_host)
            if attention:
                value = card.findChild(QLabel, "cardTitle")
                value.setProperty("status", "danger")
                value.style().unpolish(value)
                value.style().polish(value)
            self._facts.addWidget(card)
        self._facts.addStretch(1)
        self._facts_host.show()

    @staticmethod
    def _source_lines(dataset: HwInfoDataset) -> tuple[str, str]:
        """Filename once, the type, and for Excel the sheets the records came from."""
        sheets = tuple(dict.fromkeys(record.source_location for record in dataset.records if record.source_location))
        if dataset.source_type is HwInfoSourceType.EXCEL and len(sheets) > 1:
            detail = f"Type: Excel · {len(dataset.records)} records from {len(sheets)} sheets\n{', '.join(sheets)}"
        else:
            detail = f"Type: {dataset.source_type.value} · {len(dataset.records)} records"
        return dataset.source_name, detail

    def _refresh(self, *_args: object) -> None:
        dataset = self._session.dataset
        has_data = dataset is not None
        for button in (self._copy_s, self._copy_b, self._copy_table):
            button.setEnabled(has_data)
        if dataset is None:
            self._source.setText("")
            self._show_warnings(())
            self._facts_host.hide()
            self._showing.setText("")
            self._table.setRowCount(0)
            return

        name, detail = self._source_lines(dataset)
        self._source.setText(f"Source\n{name}\n{detail}")
        self._show_warnings(dataset.warnings)
        self._render_summary(dataset)

        rows = self._visible()
        self._table.setRowCount(len(rows))
        for r, record in enumerate(rows):
            cells = [
                (record.honda_part_number, Qt.AlignmentFlag.AlignLeft),
                (V.display_value(record.s_number), Qt.AlignmentFlag.AlignLeft),
                (V.display_value(record.b_number), Qt.AlignmentFlag.AlignLeft),
                (V.display_value(record.market), Qt.AlignmentFlag.AlignLeft),
                (V.display_value(record.mp), Qt.AlignmentFlag.AlignCenter),
                (record.source_type.value, Qt.AlignmentFlag.AlignCenter),
            ]
            for c, (text, alignment) in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                item.setTextAlignment(alignment | Qt.AlignmentFlag.AlignVCenter)
                item.setToolTip(text)
                self._table.setItem(r, c, item)
        self._fit_identifier_columns()
        self._showing.setText(f"Showing {len(rows)} of {len(dataset.records)} records")
