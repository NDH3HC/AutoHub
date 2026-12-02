"""MasterSheet page: open, view, edit and save one MasterSheet workbook. File work runs on a pool thread."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.mastersheet import save_service as S
from app.jobs.office_job import OfficeJobContext, OfficeJobFailure, OfficeJobRunner
from app.mastersheet.view_model import MasterSheetViewModel, RowView

_OPEN_FILTER = "MasterSheet workbook (*.xlsx)"
_SAVE_FILTER = "MasterSheet workbook (*.xlsx)"
_ROW_ROLE = int(Qt.ItemDataRole.UserRole)
_COL_ROLE = _ROW_ROLE + 1
_DIRTY_BRUSH = QBrush(QColor("#FFF3CD"))
_INVALID_BRUSH = QBrush(QColor("#F8D7DA"))


def _label(text: str, name: str, parent: QWidget | None = None) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _save_hooks(ctx: OfficeJobContext) -> S.SaveHooks:
    return S.SaveHooks(checkpoint=ctx.check_cancelled, stage=ctx.stage)


def _open_operation(path: Path) -> Callable[[OfficeJobContext], S.MasterSheetSession]:
    def operation(ctx: OfficeJobContext) -> S.MasterSheetSession:
        ctx.check_cancelled()
        try:
            return S.open_session(path)
        except S.SessionOpenError as error:
            raise OfficeJobFailure(error.reason) from error

    return operation


def _save_operation(snapshot: S.MasterSheetSession) -> Callable[[OfficeJobContext], S.SaveOutcome]:
    return lambda ctx: S.run_save(snapshot, _save_hooks(ctx))


def _save_as_operation(
    snapshot: S.MasterSheetSession, path: Path, allow_overwrite: bool
) -> Callable[[OfficeJobContext], S.SaveOutcome]:
    return lambda ctx: S.run_save_as(snapshot, path, allow_overwrite=allow_overwrite, hooks=_save_hooks(ctx))


class MasterSheetPage(QWidget):
    """Shows the open MasterSheet with dynamic columns, REQ/IMPL/CMP row types, and dirty-cell highlighting."""

    changed = Signal()

    def __init__(self, view_model: MasterSheetViewModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._vm = view_model
        self._busy = False
        self._saving = False
        self._generation = 0
        self._pending: tuple[int, Callable[[Any], None]] | None = None
        self._runner = OfficeJobRunner(self)
        self._runner.started.connect(self._on_job_started)
        self._runner.stageChanged.connect(self._on_stage)
        self._runner.finished.connect(self._on_job_finished)
        self._runner.succeeded.connect(self._on_job_succeeded)
        self._runner.failed.connect(self._on_job_failed)
        self._runner.cancelled.connect(self._on_job_cancelled)
        self._updating = False
        self._row_numbers: list[int] = []
        self._table_row_of: dict[int, int] = {}
        self._table_col_of: dict[int, int] = {}

        self._open = QPushButton("Open MasterSheet", self)
        self._open.setObjectName("masterSheetOpen")
        self._open.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open.clicked.connect(self._choose_file)

        self._save = QPushButton("Save", self)
        self._save.setObjectName("masterSheetSave")
        self._save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save.clicked.connect(self._save_clicked)

        self._save_as = QPushButton("Save As...", self)
        self._save_as.setObjectName("masterSheetSaveAs")
        self._save_as.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_as.clicked.connect(self._save_as_clicked)

        self._source = _label("", "cardDescription", self)
        self._source.setObjectName("masterSheetSource")
        self._status = _label("No MasterSheet open. Open a MasterSheet .xlsx file.", "pageDescription", self)
        self._status.setObjectName("masterSheetStatus")
        self._records = _label("", "cardDescription", self)
        self._records.setObjectName("masterSheetRecords")
        self._modified = _label("Modified: 0 cells", "cardDescription", self)
        self._modified.setObjectName("masterSheetModified")

        self._progress = QProgressBar(self)
        self._progress.setObjectName("suiteProgress")
        self._progress.setRange(0, 0)
        self._progress.hide()

        self._search = QLineEdit(self)
        self._search.setObjectName("masterSheetSearch")
        self._search.setPlaceholderText("Search displayed values ...")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._apply_search)

        self._table = QTableWidget(0, 0, self)
        self._table.setObjectName("masterSheetTable")
        self._table.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.itemChanged.connect(self._on_item_changed)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self._open)
        buttons.addWidget(self._save)
        buttons.addWidget(self._save_as)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        layout.addWidget(_label("MASTERSHEET", "pageEyebrow", self))
        layout.addWidget(_label("Source", "pageTitle", self))
        layout.addWidget(self._source)
        layout.addWidget(self._status)
        layout.addWidget(self._progress)
        layout.addLayout(buttons)
        layout.addWidget(self._search)
        layout.addWidget(self._records)
        layout.addWidget(self._modified)
        layout.addWidget(self._table, 1)

        self._render()

    # --- accessors used by tests and the shell --------------------------------------

    @property
    def view_model(self) -> MasterSheetViewModel:
        return self._vm

    @property
    def table(self) -> QTableWidget:
        return self._table

    @property
    def save_button(self) -> QPushButton:
        return self._save

    @property
    def save_as_button(self) -> QPushButton:
        return self._save_as

    @property
    def search_box(self) -> QLineEdit:
        return self._search

    @property
    def status_text(self) -> str:
        return self._status.text()

    @property
    def is_busy(self) -> bool:
        return self._busy

    def visible_row_numbers(self) -> tuple[int, ...]:
        return tuple(
            number
            for index, number in enumerate(self._row_numbers)
            if not self._table.isRowHidden(index)
        )

    # --- navigation guard -----------------------------------------------------------

    def has_unsaved_changes(self) -> bool:
        return self._vm.has_unsaved_changes

    def confirm_leave(self) -> bool:
        """True when it is safe to leave this page or replace the document.

        Save starts a background save and returns False, so the user confirms again after it finishes.
        """
        if self._saving:
            return False
        if not self._vm.has_unsaved_changes:
            return True
        choice = self._ask_unsaved()
        if choice == "discard":
            self._generation += 1
            self._vm.discard_changes()
            self._render()
            return True
        if choice == "save":
            self._save_clicked()
        return False

    def _ask_unsaved(self) -> str:
        box = QMessageBox(self)
        box.setWindowTitle("Unsaved changes")
        box.setText(f"{self._vm.dirty_count} unsaved cell(s) in {self._vm.source_name}.")
        box.setInformativeText("Save them before leaving?")
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save:
            return "save"
        if clicked is discard:
            return "discard"
        return "cancel"

    # --- background work ---------------------------------------------------------------

    def _run(
        self,
        operation: Callable[[OfficeJobContext], Any],
        *,
        stage: str,
        failure: str,
        on_done: Callable[[Any], None],
        saving: bool = False,
    ) -> None:
        if self._busy:
            return
        # Recorded before start so a job that finishes at once still finds its callback.
        self._pending = (self._generation, on_done)
        self._saving = saving
        self._runner.start(operation, stage=stage, failure_message=failure)

    def _on_job_started(self, stage: str) -> None:
        self._set_busy(True, stage)

    def _on_stage(self, text: str) -> None:
        self._status.setText(text)

    def _on_job_finished(self) -> None:
        self._saving = False
        self._set_busy(False)

    def _on_job_succeeded(self, result: Any) -> None:
        pending, self._pending = self._pending, None
        if pending is not None and pending[0] == self._generation:
            pending[1](result)

    def _on_job_failed(self, error: object) -> None:
        self._pending = None
        self._status.setText(str(error))

    def _on_job_cancelled(self) -> None:
        self._pending = None
        self._status.setText("Cancelled. The MasterSheet on screen is unchanged.")

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        if busy:
            self._status.setText(message)
        self._progress.setVisible(busy)
        self._table.setEnabled(not busy)
        self._open.setEnabled(not busy)
        self._update_buttons()

    # --- open ---------------------------------------------------------------------------

    def _pick_open_path(self) -> Path | None:
        filename, _ = QFileDialog.getOpenFileName(self, "Select MasterSheet", "", _OPEN_FILTER)
        return Path(filename) if filename else None

    def _pick_save_path(self) -> Path | None:
        filename, _ = QFileDialog.getSaveFileName(self, "Save MasterSheet As", "", _SAVE_FILTER)
        return Path(filename) if filename else None

    def _ask_overwrite(self, path: Path) -> bool:
        answer = QMessageBox.question(
            self,
            "Replace file",
            f"{path.name} already exists. Replace it? A backup of the existing file is kept.",
        )
        return answer == QMessageBox.StandardButton.Yes

    def _choose_file(self) -> None:
        if self._busy or not self.confirm_leave():
            return
        path = self._pick_open_path()
        if path is None:
            return
        self._run(
            _open_operation(path),
            stage="Reading MasterSheet...",
            failure="This MasterSheet could not be read.",
            on_done=self._on_opened,
        )

    def _on_opened(self, session: S.MasterSheetSession) -> None:
        self._generation += 1
        self._vm.attach(session)
        self._status.setText(f"Loaded {session.path.name}")
        self._render()
        self.changed.emit()

    # --- save ---------------------------------------------------------------------------

    def _save_clicked(self) -> None:
        if self._busy or not self._vm.is_loaded or not self._vm.has_unsaved_changes or self._vm.has_invalid:
            return
        session = self._vm.session
        if session is None:
            return
        self._run(
            _save_operation(S.snapshot_session(session)),
            stage="Saving MasterSheet...",
            failure="The file could not be saved.",
            on_done=lambda outcome: self._on_save_finished(session, outcome),
            saving=True,
        )

    def _on_save_finished(self, session: S.MasterSheetSession, outcome: S.SaveOutcome) -> None:
        if self._vm.session is not session:
            return
        result = S.commit(session, outcome)
        self._report_save(result)
        if result.ok:
            self._refresh_saved_cells(outcome.saved)
        else:
            self._render()

    def _save_as_clicked(self) -> None:
        if self._busy or not self._vm.is_loaded:
            return
        path = self._pick_save_path()
        if path is None:
            return
        self._start_save_as(path, allow_overwrite=False)

    def _start_save_as(self, path: Path, *, allow_overwrite: bool) -> None:
        session = self._vm.session
        if session is None:
            return
        self._run(
            _save_as_operation(S.snapshot_session(session), path, allow_overwrite),
            stage="Saving MasterSheet...",
            failure="The file could not be saved.",
            on_done=lambda outcome: self._on_save_as_finished(session, path, outcome),
            saving=True,
        )

    def _on_save_as_finished(self, session: S.MasterSheetSession, path: Path, outcome: S.SaveOutcome) -> None:
        if self._vm.session is not session:
            return
        result = S.commit(session, outcome)
        if not result.ok and result.code == S.ERR_DESTINATION_EXISTS:
            if self._ask_overwrite(path):
                self._start_save_as(path, allow_overwrite=True)
            return
        self._report_save(result)
        if result.ok:
            self._refresh_saved_cells(outcome.saved)
        else:
            self._render()

    def _report_save(self, result: S.SaveResult) -> None:
        if result.ok:
            name = result.destination.name if result.destination else self._vm.source_name
            message = f"Saved {result.saved_cells} cell(s) to {name}."
            self._status.setText(f"{message} {result.cleanup_warning}".strip())
        else:
            self._status.setText(result.reason)
        self.changed.emit()

    # --- editing ------------------------------------------------------------------------

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or self._busy:
            return
        row = item.data(_ROW_ROLE)
        column = item.data(_COL_ROLE)
        if row is None or column is None:
            return
        result = self._vm.edit(int(row), int(column), item.text())
        if not result.ok:
            self._status.setText(result.reason)
        self._refresh_item((int(row), int(column)))
        self._reveal_edited_row(int(row))
        self._update_edit_state()
        self.changed.emit()

    def _reveal_edited_row(self, row_number: int) -> None:
        """Re-test only the edited row against an active search; an empty search costs nothing."""
        query = self._search.text()
        if not query.strip():
            return
        table_row = self._table_row_of.get(row_number)
        if table_row is None:
            return
        self._table.setRowHidden(table_row, not self._vm.row_matches(row_number, query))

    def _refresh_item(self, address: tuple[int, int]) -> None:
        """Show the model's state for one edited cell: text, dirty brush, invalid tooltip. Nothing else is touched."""
        table_row = self._table_row_of.get(address[0])
        table_col = self._table_col_of.get(address[1])
        cell = self._vm.cell_view(address)
        if table_row is None or table_col is None or cell is None:
            return
        item = self._table.item(table_row, table_col)
        if item is None:
            return
        with QSignalBlocker(self._table):
            item.setText(cell.text)
            item.setBackground(_INVALID_BRUSH if cell.invalid else _DIRTY_BRUSH if cell.dirty else QBrush())
            item.setToolTip(cell.error if cell.invalid else "")

    def _update_edit_state(self) -> None:
        """Counters and buttons once per committed edit, with no grid or record scan."""
        self._modified.setText(f"Modified: {self._vm.dirty_count} cells")
        self._update_buttons()

    # --- rendering ----------------------------------------------------------------------

    def _render(self) -> None:
        loaded = self._vm.is_loaded
        self._source.setText(f"Source\n{self._vm.source_name}" if loaded else "")
        headers = self._vm.headers()
        rows: tuple[RowView, ...] = self._vm.rows()

        self._updating = True
        try:
            self._table.clearContents()
            self._table.setColumnCount(len(headers))
            self._table.setHorizontalHeaderLabels(list(headers))
            self._table.setRowCount(len(rows))
            self._row_numbers = []
            self._table_row_of = {}
            self._table_col_of = {}
            for index, row in enumerate(rows):
                self._row_numbers.append(row.row_number)
                self._table_row_of[row.row_number] = index
                for column_index, cell in enumerate(row.cells):
                    self._table_col_of.setdefault(cell.column, column_index)
                    item = QTableWidgetItem(cell.text)
                    item.setData(_ROW_ROLE, row.row_number)
                    item.setData(_COL_ROLE, cell.column)
                    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                    if cell.editable:
                        flags |= Qt.ItemFlag.ItemIsEditable
                    item.setFlags(flags)
                    if cell.invalid:
                        item.setBackground(_INVALID_BRUSH)
                        item.setToolTip(cell.error)
                    elif cell.dirty:
                        item.setBackground(_DIRTY_BRUSH)
                    self._table.setItem(index, column_index, item)
        finally:
            self._updating = False

        self._apply_search()
        self._records.setText(f"Records: {self._vm.record_count}")
        self._modified.setText(f"Modified: {self._vm.dirty_count} cells")
        self._update_buttons()

    def _refresh_saved_cells(self, saved: frozenset[tuple[int, int]]) -> None:
        """Clear the dirty state of the saved cells only: no rebuild, selection, scroll and search are kept."""
        self._updating = True
        try:
            for address in saved:
                table_row = self._table_row_of.get(address[0])
                table_col = self._table_col_of.get(address[1])
                if table_row is None or table_col is None:
                    continue
                item = self._table.item(table_row, table_col)
                if item is None:
                    continue
                cell = self._vm.cell_view(address)
                if cell is None:
                    continue
                item.setText(cell.text)
                item.setBackground(QBrush())
                item.setToolTip("")
        finally:
            self._updating = False
        self._records.setText(f"Records: {self._vm.record_count}")
        self._modified.setText(f"Modified: {self._vm.dirty_count} cells")
        self._update_buttons()

    def _apply_search(self, *_args: object) -> None:
        matches = self._vm.matching_rows(self._search.text())
        for index, number in enumerate(self._row_numbers):
            self._table.setRowHidden(index, matches is not None and number not in matches)

    def _update_buttons(self) -> None:
        loaded = self._vm.is_loaded
        self._save.setEnabled(
            loaded and not self._busy and self._vm.has_unsaved_changes and not self._vm.has_invalid
        )
        self._save_as.setEnabled(loaded and not self._busy)
        self._search.setEnabled(loaded)
