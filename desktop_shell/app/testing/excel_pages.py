"""Test module pages for the ExcelHandler suite. UI only: all Excel work goes through ExcelHandlerTestSuite."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.excel.excel_errors import ExcelHandlerError
from app.core.excel.excel_models import ProgressInfo
from app.core.excel.excel_worker import ExcelJob
from app.core.security.credential_store import CredentialStoreError
from app.core.security.excel_password_provider import ExcelPasswordProvider, ConfiguredPasswordProvider, NoPasswordProvider
from app.models import ModuleDefinition, NavigationEntry
from app.settings.privacy.credentials import build_excel_password_store
from app.shell.widgets import IconLabel
from app.testing.excel_models import ExcelRunSummary, ExcelTestParams, ExcelTestResult, ExcelTestStatus
from app.testing.excel_suite import CATALOG, ExcelHandlerTestSuite, com_available
from app.testing.suite_card import SuiteCard
from app.testing.suite_registry import EXCEL_SUITE, PPTX_SUITE, SUITES
from app.theme.tokens import METRICS

_STATUS_MARK = {
    ExcelTestStatus.PASSED: "✓",
    ExcelTestStatus.FAILED: "✕",
    ExcelTestStatus.SKIPPED: "○",
    ExcelTestStatus.CANCELLED: "■",
}
_ENGINE_CHOICES = (("Auto", "auto"), ("openpyxl", "openpyxl"), ("COM", "com"))
_DEFAULT_RANGE = "A1:D5"
_FIRST_SHEET = ("(first sheet)", "")
_DEFAULT_SELECTED = frozenset(case.id for case in CATALOG if not case.destructive and not case.requires_com)


def _configured_provider() -> ExcelPasswordProvider:
    """Saved passwords from Credential Manager; no passwords if the backend is unavailable."""
    try:
        return ConfiguredPasswordProvider(build_excel_password_store())
    except (CredentialStoreError, ImportError):
        return NoPasswordProvider()


class ExcelSession(QObject):
    """One per Test module: holds the latest summary so a Results page built later still shows it."""

    summaryChanged = Signal(object)
    activeSuiteChanged = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.last_summary: ExcelRunSummary | None = None
        self.active_suite_id: str = EXCEL_SUITE.id

    def activate_suite(self, suite_id: str) -> None:
        if suite_id != self.active_suite_id:
            self.active_suite_id = suite_id
            self.activeSuiteChanged.emit(suite_id)

    def publish(self, summary: ExcelRunSummary) -> None:
        self.last_summary = summary
        self.summaryChanged.emit(summary)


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


def _button(text: str, name: str, parent: QWidget | None = None) -> QPushButton:
    button = QPushButton(text, parent)
    button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _combo(parent: QWidget) -> QComboBox:
    combo = QComboBox(parent)
    combo.setObjectName("themeSelector")
    combo.setCursor(Qt.CursorShape.PointingHandCursor)
    return combo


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


class SuitesPage(QWidget):
    """Pick a workbook, choose engine and tests, run them in the background, and show progress."""

    # Carries sheet names from a pool thread to the UI thread; the combo is only written on the UI thread.
    worksheetsLoaded = Signal(object, object)

    def __init__(self, session: ExcelSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._session = session
        self._suite = ExcelHandlerTestSuite(password_provider=_configured_provider())
        self._source: Path | None = None
        self.worksheetsLoaded.connect(self._populate_worksheets)
        self._job: ExcelJob | None = None
        self._sheet_job: ExcelJob | None = None
        self._checks: dict[str, QCheckBox] = {}
        self._com_ok = com_available()

        body, layout = _body(self)
        layout.addLayout(_header("TEST", "Excel Handler", "Test Excel workbook operations and engine behavior.", "test", body))
        layout.addWidget(self._file_card(body))
        layout.addWidget(self._tests_card(body))
        layout.addWidget(self._params_card(body))
        layout.addWidget(self._run_card(body))
        layout.addStretch(1)
        _page_shell(body, self)
        self._refresh()

    # --- sections -----------------------------------------------------------

    def _file_card(self, parent: QWidget) -> QFrame:
        card = _card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(_label("Excel workbook", "cardTitle", card))
        self._select = _button("Select Excel file...", "primaryButton", card)
        self._select.clicked.connect(self._choose_file)
        layout.addWidget(self._select, 0, Qt.AlignmentFlag.AlignLeft)
        self._file_info = _label("No workbook selected. Accepted: .xlsx, .xlsm", "cardDescription", card)
        layout.addWidget(self._file_info)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(_label("Engine", "settingRowTitle", card))
        self._engine = _combo(card)
        for text, value in _ENGINE_CHOICES:
            self._engine.addItem(text, value)
        self._engine.setFixedWidth(180)
        self._engine.currentIndexChanged.connect(lambda _i: self._refresh())
        row.addWidget(self._engine)
        row.addStretch(1)
        layout.addLayout(row)
        return card

    def _tests_card(self, parent: QWidget) -> QFrame:
        card = _card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        groups: dict[str, list] = {}
        for case in CATALOG:
            groups.setdefault(case.group, []).append(case)
        for group, cases in groups.items():
            layout.addWidget(_label(group, "sectionTitle", card))
            for case in cases:
                check = QCheckBox(case.name, card)
                check.setObjectName("testCheck")
                check.setChecked(case.id in _DEFAULT_SELECTED)
                check.setCursor(Qt.CursorShape.PointingHandCursor)
                check.toggled.connect(lambda _c: self._refresh())
                if case.destructive:
                    check.setToolTip("Writes only to a temporary copy; the source is never changed.")
                if case.requires_com:
                    check.setToolTip("Uses installed Microsoft Excel through COM.")
                self._checks[case.id] = check
                layout.addWidget(check)
        self._com_note = _label("", "cardDescription", card)
        layout.addWidget(self._com_note)
        return card

    def _params_card(self, parent: QWidget) -> QFrame:
        card = _card()
        layout = QGridLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(8)
        layout.addWidget(_label("Optional parameters", "cardTitle", card), 0, 0, 1, 2)
        layout.addWidget(_label("Worksheet", "settingRowTitle", card), 1, 0)
        self._worksheet = _combo(card)
        self._worksheet.addItem(*_FIRST_SHEET)
        layout.addWidget(self._worksheet, 1, 1)
        layout.addWidget(_label("Cell/Range", "settingRowTitle", card), 2, 0)
        self._range = QLineEdit(_DEFAULT_RANGE, card)
        self._range.setObjectName("settingsSearch")
        layout.addWidget(self._range, 2, 1)
        layout.addWidget(_label("Header", "settingRowTitle", card), 3, 0)
        self._header_name = QLineEdit(card)
        self._header_name.setObjectName("settingsSearch")
        self._header_name.setPlaceholderText("Leave empty to check headers only")
        layout.addWidget(self._header_name, 3, 1)
        layout.setColumnStretch(1, 1)
        return card

    def _run_card(self, parent: QWidget) -> QFrame:
        card = _card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        self._progress_text = _label("Idle.", "cardDescription", card)
        self._progress = QProgressBar(card)
        self._progress.setObjectName("suiteProgress")
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        layout.addWidget(self._progress_text)
        layout.addWidget(self._progress)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self._cancel_button = _button("Cancel", "secondaryButton", card)
        self._cancel_button.clicked.connect(self._cancel_run)
        self._run_button = _button("Run Tests", "primaryButton", card)
        self._run_button.clicked.connect(self._start_run)
        buttons.addWidget(self._cancel_button)
        buttons.addWidget(self._run_button)
        layout.addLayout(buttons)
        return card

    # --- behavior -----------------------------------------------------------

    def _choose_file(self) -> None:
        if self._busy():
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Select Excel workbook", "", "Excel workbooks (*.xlsx *.xlsm)")
        if not filename:
            return
        try:
            self._source = self._suite.validate_source(filename)
        except ExcelHandlerError as error:
            self._source = None
            self._file_info.setText(str(error).split(" | ")[0])
            self._refresh()
            return
        self._file_info.setText(f"{self._source.name}  •  {self._source.suffix.lower().lstrip('.')}")
        self._populate_worksheets(self._source, ())
        self._request_sheets(self._source)
        self._refresh()

    def _request_sheets(self, source: Path) -> None:
        """Read the sheet list on a pool thread through the suite, the same path a run uses."""
        suite = self._suite

        def operation(is_cancelled, report):  # noqa: ANN001
            summary = suite.run(
                source,
                ("list_sheets",),
                ExcelTestParams(),
                progress=report,
                is_cancelled=is_cancelled,
            )
            return summary.worksheet_names

        job = ExcelJob(operation)
        job.signals.finished.connect(lambda names: self._on_sheets_done(source, names))
        job.signals.failed.connect(lambda _error: self._on_sheets_done(source, ()))
        self._sheet_job = job
        QThreadPool.globalInstance().start(job)

    def _on_sheets_done(self, source: Path, names: object) -> None:
        self._sheet_job = None
        self._populate_worksheets(source, names)

    def _populate_worksheets(self, source: object, names: object) -> None:
        """Single writer of the Worksheet combo: a list applies only to the file it was read from."""
        if self._source is None or str(source) != str(self._source):
            return
        previous = str(self._worksheet.currentData() or "")
        self._worksheet.blockSignals(True)
        try:
            self._worksheet.clear()
            self._worksheet.addItem(*_FIRST_SHEET)
            seen: set[str] = set()
            for name in names or ():
                text = str(name)
                if text and text not in seen:
                    seen.add(text)
                    self._worksheet.addItem(text, text)
            index = self._worksheet.findData(previous) if previous else 0
            self._worksheet.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self._worksheet.blockSignals(False)
        self._refresh()

    def _selected_test_ids(self) -> tuple[str, ...]:
        return tuple(case_id for case_id, check in self._checks.items() if check.isChecked())

    def _params(self) -> ExcelTestParams:
        return ExcelTestParams(
            worksheet=str(self._worksheet.currentData() or ""),
            cell_range=self._range.text().strip() or _DEFAULT_RANGE,
            header=self._header_name.text().strip(),
            engine=str(self._engine.currentData()),
        )

    def _busy(self) -> bool:
        return self._job is not None

    def _refresh(self) -> None:
        busy = self._busy()
        for case in CATALOG:
            if case.requires_com:
                self._checks[case.id].setEnabled(self._com_ok and not busy)
        self._com_note.setText("" if self._com_ok else "Microsoft Excel COM is not available; COM tests will be skipped.")
        self._select.setEnabled(not busy)
        self._engine.setEnabled(not busy)
        self._worksheet.setEnabled(not busy and self._source is not None)
        self._run_button.setEnabled(self._source is not None and bool(self._selected_test_ids()) and not busy)
        self._run_button.setToolTip("" if self._source else "Select a workbook first.")
        self._cancel_button.setEnabled(busy)

    def _start_run(self) -> None:
        if self._source is None or not self._selected_test_ids() or self._busy():
            return
        source = self._source
        ids = self._selected_test_ids()
        params = self._params()
        suite = self._suite

        def operation(is_cancelled, report):  # noqa: ANN001
            return suite.run(
                source,
                ids,
                params,
                progress=report,
                is_cancelled=is_cancelled,
                on_worksheets=lambda names: self.worksheetsLoaded.emit(str(source), names),
            )

        job = ExcelJob(operation)
        job.signals.progress.connect(self._on_progress)
        job.signals.finished.connect(self._on_finished)
        job.signals.failed.connect(self._on_failed)
        job.signals.cancelled.connect(self._on_cancelled)
        self._job = job
        self._progress.setValue(0)
        self._progress_text.setText("Opening workbook...")
        self._refresh()
        QThreadPool.globalInstance().start(job)

    def run_selected(self) -> None:
        """Keyboard entry point (Ctrl+Enter); same guards as the Run Tests button."""
        self._start_run()

    def cancel_run(self) -> None:
        """Keyboard entry point (Esc); only acts while a run is active."""
        if self._job is not None:
            self._job.cancel()
            self._progress_text.setText("Cancelling...")

    def _cancel_run(self) -> None:
        self.cancel_run()

    def _on_progress(self, info: ProgressInfo) -> None:
        self._progress.setValue(max(0, min(100, info.percent)))
        detail = info.message or info.stage.value
        if info.worksheet:
            detail = f"{detail}: {info.worksheet}"
        self._progress_text.setText(detail)

    def _on_finished(self, summary: object) -> None:
        self._job = None
        self._progress.setValue(100)
        self._progress_text.setText("Completed. See Results.")
        self._session.publish(summary)
        self._refresh()

    def _on_failed(self, error: object) -> None:
        self._job = None
        message = str(error).split(" | ")[0] if isinstance(error, ExcelHandlerError) else "Run failed."
        self._progress_text.setText(message)
        self._refresh()

    def _on_cancelled(self) -> None:
        self._job = None
        self._progress_text.setText("Cancelled. Temporary files were removed.")
        self._refresh()


class ResultsPage(QWidget):
    """Summary card and per-test rows; selecting a row shows its sanitized details."""

    def __init__(self, session: ExcelSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._summary: ExcelRunSummary | None = None
        self._summary_label = _label("No test run yet. Run tests from Suites.", "cardDescription", self)
        self._rows = QListWidget(self)
        self._rows.setObjectName("resultRows")
        self._rows.currentItemChanged.connect(self._on_current_changed)
        self._details = _label("No test results yet.", "cardDescription", self)

        body, layout = _body(self)
        layout.addLayout(_header("TEST", "Results", "Excel Handler test results.", "chart", body))
        summary = _card()
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(20, 16, 20, 16)
        summary_layout.addWidget(self._summary_label)
        layout.addWidget(summary)
        layout.addWidget(self._rows)
        details = _card()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(20, 16, 20, 16)
        details_layout.addWidget(self._details)
        layout.addWidget(details)
        layout.addStretch(1)
        _page_shell(body, self)
        session.summaryChanged.connect(self.show_summary)
        if session.last_summary is not None:
            self.show_summary(session.last_summary)

    def show_summary(self, summary: ExcelRunSummary) -> None:
        self._summary = summary
        self._summary_label.setText(
            f"Status: {summary.status.value}\n"
            f"Engine: {summary.engine}\n"
            f"Workbook: {summary.workbook_name}\n"
            f"Duration: {summary.duration_ms / 1000:.2f} s\n"
            f"Tests: {summary.passed} passed, {summary.failed} failed, {summary.skipped} skipped"
        )
        self._rows.clear()
        for result in summary.results:
            item = QListWidgetItem(_row_text(result))
            item.setData(Qt.ItemDataRole.UserRole, result)
            self._rows.addItem(item)
        if not summary.results:
            self._details.setText("No test results yet.")
            return
        self._rows.setCurrentRow(0)
        self._render(self._rows.item(0))

    def _on_current_changed(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self._render(current)

    def _render(self, item: QListWidgetItem | None) -> None:
        """Single render path for mouse and keyboard; the row carries the ExcelTestResult it shows."""
        if self._summary is None or not self._summary.results:
            self._details.setText("No test results yet.")
            return
        result = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if result is None:
            self._details.setText("Select a result to see details.")
            return
        self._details.setText("\n".join(_details_lines_for(result, self._summary.workbook_name)))


_DETAIL_FIELDS: tuple[tuple[str, str], ...] = (
    ("worksheet", "Worksheet"),
    ("range", "Range"),
    ("rows", "Rows"),
    ("columns", "Columns"),
    ("count", "Worksheets"),
)


def _details_lines_for(result: ExcelTestResult, workbook_name: str) -> list[str]:
    lines = [
        f"Test: {result.name}",
        f"Status: {result.status.value}",
        f"Engine: {result.engine}",
        f"Workbook: {workbook_name}",
    ]
    lines += [f"{label}: {result.details[key]}" for key, label in _DETAIL_FIELDS if key in result.details]
    if "value" in result.details:
        lines.append(f"Value: {_format_value(result.details['value'])}")
    if "values_preview" in result.details:
        lines += _preview_lines(result.details)
    if "worksheets" in result.details:
        lines += ["", "Worksheets:"] + [f"- {name}" for name in result.details["worksheets"]]
    lines += [f"Duration: {result.duration_ms} ms", f"Message: {result.message or '-'}"]
    return lines


def _format_value(value: object) -> str:
    """Readable scalar: empty cells show as <empty>; values are already plain Python."""
    if value is None or value == "":
        return "<empty>"
    return str(value)


def _preview_lines(details: dict) -> list[str]:
    lines = ["Values:"]
    lines += [f"{address}: {_format_value(value)}" for address, value in details["values_preview"]]
    if details.get("preview_limited"):
        lines.append(f"Preview limited to first {len(details['values_preview'])} cells.")
        lines.append(f"Total: {details.get('preview_total', 0)} cells")
    return lines


def _row_text(result: ExcelTestResult) -> str:
    mark = _STATUS_MARK.get(result.status, "•")
    duration = "" if result.status is ExcelTestStatus.SKIPPED else f"  {result.duration_ms} ms"
    return f"{mark}  {result.name}   {result.status.value}{duration}"


_CARD_MIN_WIDTH = 280
_CARD_GAP = 14
_MAX_CARD_COLUMNS = 3


class SuiteCardGrid(QWidget):
    """Lays out suite cards in up to three equal columns; re-lays out only when the column count changes."""

    def __init__(self, cards: list[SuiteCard], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cards = cards
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(_CARD_GAP)
        self._grid.setVerticalSpacing(_CARD_GAP)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._relayout(self._column_count(self.width()))

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        columns = self._column_count(event.size().width())
        if columns != self._columns:
            self._relayout(columns)

    def _column_count(self, width: int) -> int:
        if width <= 0:
            return 1
        return max(1, min(_MAX_CARD_COLUMNS, width // (_CARD_MIN_WIDTH + _CARD_GAP)))

    def _relayout(self, columns: int) -> None:
        self._columns = columns
        while self._grid.count():
            self._grid.takeAt(0)
        for column in range(_MAX_CARD_COLUMNS):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)
        for index, card in enumerate(self._cards):
            self._grid.addWidget(card, index // columns, index % columns)
        for column in range(_MAX_CARD_COLUMNS):
            self._grid.setColumnMinimumWidth(column, _CARD_MIN_WIDTH if column < columns else 0)


class OverviewPage(QWidget):
    """One shared SuiteCard per registered suite; Open Suite activates that suite and opens Test > Suites."""

    def __init__(
        self,
        module_key: str,
        navigate: Callable[[str, str], None],
        open_suite: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        body, layout = _body(self)
        layout.addLayout(_header("TEST", "Overview", "Test suites available in AutoHub.", "test", body))
        cards = [SuiteCard(suite, lambda suite_id: open_suite(suite_id), body) for suite in SUITES]
        layout.addWidget(SuiteCardGrid(cards, body))
        layout.addStretch(1)
        _page_shell(body, self)


def build_test_pages(
    module: ModuleDefinition,
    entry: NavigationEntry,
    session: ExcelSession,
    navigate: Callable[[str, str], None],
    pptx_session: PptxSession | None = None,
) -> QWidget:
    """Page factory for the Test module; the active suite decides which suite's page is shown."""
    # Imported here: the PPTX pages reuse this module's layout helpers, so a module-level import would be circular.
    from app.testing.pptx_pages import PptxResultsPage, PptxSession, PptxSuitesPage
    from app.testing.suite_switcher import SuiteSwitcher

    pptx = pptx_session or PptxSession()
    if entry.key == "suites":
        return SuiteSwitcher(
            {EXCEL_SUITE.id: SuitesPage(session), PPTX_SUITE.id: PptxSuitesPage(pptx)},
            session.active_suite_id,
            session.activeSuiteChanged,
        )
    if entry.key == "results":
        return SuiteSwitcher(
            {EXCEL_SUITE.id: ResultsPage(session), PPTX_SUITE.id: PptxResultsPage(pptx)},
            session.active_suite_id,
            session.activeSuiteChanged,
        )

    def open_suite(suite_id: str) -> None:
        session.activate_suite(suite_id)
        navigate(module.key, "suites")

    return OverviewPage(module.key, navigate, open_suite)

