"""PPTX Handler pages: Suites and Results. UI only; every PowerPoint operation runs through PptxHandlerTestSuite.

Worker threads never touch widgets. They emit signals; the UI thread writes the controls and the result list.
"""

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
    QVBoxLayout,
    QWidget,
)

from app.core.excel.excel_worker import ExcelJob
from app.core.pptx.pptx_errors import PptxHandlerError
from app.core.pptx.pptx_models import PptxEngineType
from app.core.pptx.pptx_options import PRESENTATION_EXTENSIONS
from app.core.security.credential_store import CredentialStoreError
from app.core.security.excel_password_provider import ConfiguredPasswordProvider, NoPasswordProvider
from app.settings.privacy.credentials import build_powerpoint_password_store
from app.testing.excel_pages import _body, _button, _card, _header, _label, _page_shell
from app.testing.excel_suite import com_available
from app.testing.pptx_suite_runner import CATALOG, DEFAULT_SELECTED, PptxHandlerTestSuite
from app.testing.pptx_test_models import PptxRunSummary, PptxTestResult, PptxTestStatus, SlideOption

_STATUS_MARK = {
    PptxTestStatus.PASSED: "✓",
    PptxTestStatus.FAILED: "✕",
    PptxTestStatus.SKIPPED: "○",
    PptxTestStatus.CANCELLED: "■",
}
_ENGINE_CHOICES = (("Auto", "auto"), ("python-pptx", "python-pptx"), ("COM", "com"))
_FIRST_SLIDE = ("(first slide)", None)


class PptxSession(QObject):
    """Holds the latest PPTX run so Results survives navigation; separate from the Excel session."""

    summaryChanged = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.last_summary: PptxRunSummary | None = None

    def publish(self, summary: PptxRunSummary) -> None:
        self.last_summary = summary
        self.summaryChanged.emit(summary)


def _configured_passwords() -> Callable[[], tuple[str, ...]]:
    """Saved PowerPoint passwords in order; none if the Windows backend is unavailable."""
    try:
        provider = ConfiguredPasswordProvider(build_powerpoint_password_store())
    except (CredentialStoreError, ImportError):
        provider = NoPasswordProvider()
    return provider.get_password_candidates


class PptxSuitesPage(QWidget):
    """Pick a presentation, choose tests and parameters, run them in the background, and show progress."""

    # Slide metadata crosses from a worker thread to the UI thread through this signal only.
    slidesLoaded = Signal(object, object)

    def __init__(self, session: PptxSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._session = session
        self._suite = PptxHandlerTestSuite(password_candidates=_configured_passwords())
        self._source: Path | None = None
        self._job: ExcelJob | None = None
        self._slides_job: ExcelJob | None = None
        self._checks: dict[str, QCheckBox] = {}
        self._com_ok = com_available()
        self.slidesLoaded.connect(self._populate_slides)

        body, layout = _body(self)
        layout.addLayout(_header("TEST", "PPTX Handler", "Test PowerPoint presentation operations and engine behavior.", "test", body))
        layout.addWidget(self._file_card(body))
        layout.addWidget(self._tests_card(body))
        layout.addWidget(self._params_card(body))
        layout.addWidget(self._run_card(body))
        layout.addStretch(1)
        _page_shell(body, self)
        self._refresh()

    # --- sections ------------------------------------------------------------------

    def _file_card(self, parent: QWidget) -> QFrame:
        card = _card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(_label("Presentation file", "cardTitle", card))
        self._select = _button("Select PowerPoint file...", "primaryButton", card)
        self._select.clicked.connect(self._choose_file)
        layout.addWidget(self._select, 0, Qt.AlignmentFlag.AlignLeft)
        self._file_info = _label("No presentation selected. Accepted: .pptx, .pptm", "cardDescription", card)
        self._file_info.setObjectName("pptxFileInfo")
        layout.addWidget(self._file_info)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(_label("Engine", "settingRowTitle", card))
        self._engine = QComboBox(card)
        self._engine.setObjectName("themeSelector")
        self._engine.setCursor(Qt.CursorShape.PointingHandCursor)
        for text, value in _ENGINE_CHOICES:
            self._engine.addItem(text, value)
        self._engine.setFixedWidth(180)
        self._engine.currentIndexChanged.connect(lambda _i: self._refresh())
        row.addWidget(self._engine)
        row.addStretch(1)
        layout.addLayout(row)
        self._engine_note = _label("", "cardDescription", card)
        self._engine_note.setObjectName("pptxEngineNote")
        layout.addWidget(self._engine_note)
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
                check.setChecked(case.id in DEFAULT_SELECTED)
                check.setCursor(Qt.CursorShape.PointingHandCursor)
                check.toggled.connect(lambda _c: self._refresh())
                if case.destructive:
                    check.setToolTip("Runs on a temporary copy; the selected presentation is never changed.")
                if case.requires_com:
                    check.setToolTip("Uses installed Microsoft PowerPoint through COM.")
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

        layout.addWidget(_label("Slide", "settingRowTitle", card), 1, 0)
        self._slide = QComboBox(card)
        self._slide.setObjectName("themeSelector")
        self._slide.addItem(*_FIRST_SLIDE)
        layout.addWidget(self._slide, 1, 1)

        layout.addWidget(_label("Text to find", "settingRowTitle", card), 2, 0)
        self._find = QLineEdit(card)
        self._find.setObjectName("settingsSearch")
        layout.addWidget(self._find, 2, 1)

        layout.addWidget(_label("Replacement text", "settingRowTitle", card), 3, 0)
        self._replacement = QLineEdit(card)
        self._replacement.setObjectName("settingsSearch")
        layout.addWidget(self._replacement, 3, 1)

        layout.addWidget(_label("Output folder", "settingRowTitle", card), 4, 0)
        output_row = QHBoxLayout()
        self._output_dir: Path | None = None
        self._output_edit = QLineEdit(card)
        self._output_edit.setObjectName("settingsSearch")
        self._output_edit.setPlaceholderText("Select output folder for PDF and image exports")
        self._output_edit.setReadOnly(True)
        output_row.addWidget(self._output_edit, 1)
        self._output_button = _button("Browse...", "secondaryButton", card)
        self._output_button.clicked.connect(self._choose_output)
        output_row.addWidget(self._output_button)
        layout.addLayout(output_row, 4, 1)

        self._hidden = QCheckBox("Include hidden slides in PDF", card)
        self._hidden.setObjectName("testCheck")
        self._hidden.setEnabled(False)
        self._hidden.setToolTip("Hidden-slide inclusion is not supported by the current PowerPoint export backend.")
        layout.addWidget(self._hidden, 5, 1)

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
        self._cancel_button.clicked.connect(self.cancel_run)
        self._run_button = _button("Run Tests", "primaryButton", card)
        self._run_button.clicked.connect(self._start_run)
        buttons.addWidget(self._cancel_button)
        buttons.addWidget(self._run_button)
        layout.addLayout(buttons)
        return card

    # --- behaviour -----------------------------------------------------------------

    def _choose_file(self) -> None:
        if self._busy():
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Select PowerPoint presentation", "", "PowerPoint presentations (*.pptx *.pptm)")
        if not filename:
            return
        path = Path(filename)
        if path.suffix.lower() not in PRESENTATION_EXTENSIONS:
            self._source = None
            self._file_info.setText("Select a .pptx or .pptm presentation.")
            self._populate_slides(None, ())
            self._refresh()
            return
        self._source = path
        self._file_info.setText(f"{path.name}  •  {path.suffix.lower().lstrip('.')}")
        self._populate_slides(path, ())
        self._request_slides(path)
        self._refresh()

    def _request_slides(self, source: Path) -> None:
        """Read the slide list through the suite on a pool thread; the result returns through slidesLoaded."""
        from app.core.excel.excel_worker import ExcelJob

        suite = self._suite

        def operation(is_cancelled, report):  # noqa: ANN001
            summary = suite.run(
                source,
                ("pptx_list_slides",),
                engine="auto",
                progress=lambda _text, _pct: None,
                is_cancelled=is_cancelled,
            )
            return summary.slides

        job = ExcelJob(operation)
        job.signals.finished.connect(lambda slides: self.slidesLoaded.emit(str(source), tuple(slides)))
        job.signals.failed.connect(lambda _error: self.slidesLoaded.emit(str(source), ()))
        self._slides_job = job
        QThreadPool.globalInstance().start(job)

    def _populate_slides(self, source: object, slides: object) -> None:
        """Single writer of the Slide selector. A list applies only to the presentation it was read from."""
        if self._source is None or str(source) != str(self._source):
            if source is None:
                self._reset_slides()
            return
        previous = self._slide.currentData()
        self._slide.blockSignals(True)
        try:
            self._slide.clear()
            self._slide.addItem(*_FIRST_SLIDE)
            seen: set[int] = set()
            for slide in slides or ():
                if not isinstance(slide, SlideOption) or slide.slide_number in seen:
                    continue
                seen.add(slide.slide_number)
                self._slide.addItem(slide.display_text, slide.slide_number)
            index = self._slide.findData(previous) if isinstance(previous, int) else 0
            self._slide.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self._slide.blockSignals(False)
        self._refresh()

    def _reset_slides(self) -> None:
        self._slide.blockSignals(True)
        try:
            self._slide.clear()
            self._slide.addItem(*_FIRST_SLIDE)
        finally:
            self._slide.blockSignals(False)

    def _choose_output(self) -> None:
        if self._busy():
            return
        folder = QFileDialog.getExistingDirectory(self, "Select output folder")
        if not folder:
            return
        self._output_dir = Path(folder)
        self._output_edit.setText(folder)
        self._refresh()

    def _selected_test_ids(self) -> tuple[str, ...]:
        return tuple(case_id for case_id, check in self._checks.items() if check.isChecked())

    def _selected_slide_number(self) -> int | None:
        """'(first slide)' resolves to None here; the suite then uses the first real slide."""
        value = self._slide.currentData()
        return value if isinstance(value, int) else None

    def _busy(self) -> bool:
        return self._job is not None

    def _refresh(self) -> None:
        busy = self._busy()
        engine = str(self._engine.currentData())
        for case in CATALOG:
            if case.requires_com:
                self._checks[case.id].setEnabled(self._com_ok and not busy)
        self._com_note.setText("" if self._com_ok else "Microsoft PowerPoint COM is not available; COM tests will be skipped.")
        self._engine_note.setText(_engine_note(engine))
        self._select.setEnabled(not busy)
        self._engine.setEnabled(not busy)
        self._output_button.setEnabled(not busy)
        self._find.setEnabled(not busy)
        self._replacement.setEnabled(not busy)
        self._slide.setEnabled(not busy and self._source is not None)
        self._run_button.setEnabled(self._source is not None and bool(self._selected_test_ids()) and not busy)
        self._run_button.setToolTip("" if self._source else "Select a presentation first.")
        self._cancel_button.setEnabled(busy)

    def _start_run(self) -> None:
        if self._source is None or not self._selected_test_ids() or self._busy():
            return
        from app.core.excel.excel_worker import ExcelJob

        source = self._source
        ids = self._selected_test_ids()
        engine = str(self._engine.currentData())
        slide = self._selected_slide_number()
        output = self._output_dir
        suite = self._suite

        def operation(is_cancelled, report):  # noqa: ANN001
            def progress(text: str, percent: int) -> None:
                from app.core.excel.excel_models import ExcelOperationStage, ProgressInfo

                report(ProgressInfo(ExcelOperationStage.READING, percent, message=text))

            return suite.run(
                source,
                ids,
                engine=engine,
                selected_slide=slide,
                output_dir=output,
                progress=progress,
                is_cancelled=is_cancelled,
                on_slides=lambda slides: self.slidesLoaded.emit(str(source), tuple(slides)),
            )

        job = ExcelJob(operation)
        job.signals.progress.connect(self._on_progress)
        job.signals.finished.connect(self._on_finished)
        job.signals.failed.connect(self._on_failed)
        job.signals.cancelled.connect(self._on_cancelled)
        self._job = job
        self._progress.setValue(0)
        self._progress_text.setText("Opening presentation...")
        self._refresh()
        QThreadPool.globalInstance().start(job)

    def run_selected(self) -> None:
        """Ctrl+Enter entry point, forwarded by the shell only while this page is active."""
        if self._busy():
            return
        self._start_run()

    def cancel_run(self) -> None:
        """Esc entry point, forwarded by the shell only while this page is active; acts only during a run."""
        if self._job is not None:
            self._job.cancel()
            self._progress_text.setText("Cancelling...")

    def _on_progress(self, info: object) -> None:
        percent = int(getattr(info, "percent", 0))
        self._progress.setValue(max(0, min(100, percent)))
        self._progress_text.setText(str(getattr(info, "message", "")) or "Working...")

    def _on_finished(self, summary: object) -> None:
        self._job = None
        self._progress.setValue(100)
        if isinstance(summary, PptxRunSummary):
            self._progress_text.setText(f"{summary.status.value}. See Results.")
            self._session.publish(summary)
        else:
            self._progress_text.setText("Completed. See Results.")
        self._refresh()

    def _on_failed(self, error: object) -> None:
        self._job = None
        message = str(error).split(" | ")[0] if isinstance(error, PptxHandlerError) else "Run failed."
        self._progress_text.setText(message)
        self._refresh()

    def _on_cancelled(self) -> None:
        self._job = None
        self._progress_text.setText("Cancelled. Temporary files were removed.")
        self._refresh()


def _engine_note(engine: str) -> str:
    if engine == PptxEngineType.COM.value:
        return "COM: native PowerPoint operations only; read tests use python-pptx."
    if engine == PptxEngineType.PYTHON_PPTX.value:
        return "python-pptx: reads and edits on a copy; PDF and image export require COM."
    return "Auto: python-pptx by default; COM only for native operations."


def pptx_details_lines(result: PptxTestResult, presentation_name: str) -> list[str]:
    """Readable details from structured fields only; never parsed from the row text."""
    lines = [
        f"Test: {result.name}",
        f"Status: {result.status.value}",
        f"Engine: {result.engine}",
        f"Presentation: {presentation_name}",
    ]
    if result.slide_number is not None:
        lines.append(f"Slide: {result.slide_number}")
    if result.slide_title is not None:
        lines.append(f"Title: {result.slide_title or '(Untitled)'}")
    if result.slide_count is not None:
        lines.append(f"Slides: {result.slide_count}")
    if result.slides:
        lines.append("")
        lines.append("Slides:")
        lines += [f"{slide.display_text}" for slide in result.slides]
    if result.text_preview is not None:
        lines.append("")
        lines.append("Text preview:")
        lines.append(result.text_preview if result.text_preview else "(no text)")
        if result.text_truncated:
            lines.append("Preview truncated.")
    if result.output_paths:
        lines.append(f"Output files: {len(result.output_paths)}")
        lines += [f"- {path.name}" for path in result.output_paths]
    if "output_format" in result.error_details:
        lines.append(f"Output format: {result.error_details['output_format']}")
    if "hidden_slide_note" in result.error_details:
        lines.append(f"Note: {result.error_details['hidden_slide_note']}")
    lines += [f"Duration: {result.duration_ms} ms", f"Message: {result.message or '-'}"]
    return lines


def _row_text(result: PptxTestResult) -> str:
    mark = _STATUS_MARK.get(result.status, "•")
    duration = "" if result.status is PptxTestStatus.SKIPPED else f"  {result.duration_ms} ms"
    return f"{mark}  {result.name}   {result.status.value}{duration}"


class PptxResultsPage(QWidget):
    """Summary, per-test rows, and details rendered from PptxTestResult fields; the first result is auto-selected."""

    def __init__(self, session: PptxSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._summary: PptxRunSummary | None = None
        self._summary_label = _label("No test run yet. Run tests from Suites.", "cardDescription", self)
        self._rows = QListWidget(self)
        self._rows.setObjectName("resultRows")
        self._rows.currentItemChanged.connect(self._on_current_changed)
        self._details = _label("No test results yet.", "cardDescription", self)
        self._details.setObjectName("pptxDetails")

        body, layout = _body(self)
        layout.addLayout(_header("TEST", "PPTX Results", "PPTX Handler test results.", "chart", body))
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

    def show_summary(self, summary: PptxRunSummary) -> None:
        self._summary = summary
        self._summary_label.setText(
            f"Status: {summary.status.value}\n"
            f"Engine: {summary.engine}\n"
            f"Presentation: {summary.presentation_name}\n"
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
        if self._summary is None or not self._summary.results:
            self._details.setText("No test results yet.")
            return
        result = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if result is None:
            self._details.setText("Select a result to see details.")
            return
        self._details.setText("\n".join(pptx_details_lines(result, self._summary.presentation_name)))
