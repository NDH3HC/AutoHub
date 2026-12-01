"""MasterSheet page: open, view, edit and save one MasterSheet workbook. File work runs on a pool thread."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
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


class _Signals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class _Worker(QRunnable):
    """Runs one file job on a pool thread. It never touches widgets."""

    def __init__(self, job: Callable[[], Any], failure: str) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._job = job
        self._failure = failure
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self._job()
        except S.SessionOpenError as error:
            self.signals.failed.emit(error.reason)
        except Exception:  # noqa: BLE001 - every failure must clear the busy state
            self.signals.failed.emit(self._failure)
        else:
            self.signals.finished.emit(result)


class MasterSheetPage(QWidget):
    """Shows the open MasterSheet with dynamic columns, REQ/IMPL/CMP row types, and dirty-cell highlighting."""

    changed = Signal()

    def __init__(self, view_model: MasterSheetViewModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._vm = view_model
        self._busy = False
        self._worker: _Worker | None = None
        self._updating = False
        self._row_numbers: list[int] = []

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
        if not self._vm.has_unsaved_changes:
            return True
        choice = self._ask_unsaved()
        if choice == "discard":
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

    def _run(self, job: Callable[[], Any], failure: str, message: str, on_done: Callable[[Any], None]) -> None:
        if self._busy:
            return
        self._set_busy(True, message)
        worker = _Worker(job, failure)
        worker.signals.finished.connect(lambda result: self._finish(on_done, result))
        worker.signals.failed.connect(self._fail)
        self._worker = worker
        QThreadPool.globalInstance().start(worker)

    def _finish(self, on_done: Callable[[Any], None], result: Any) -> None:
        self._worker = None
        self._set_busy(False)
        on_done(result)

    def _fail(self, message: str) -> None:
        self._worker = None
        self._set_busy(False)
        self._status.setText(message)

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
        if not self.confirm_leave():
            return
        path = self._pick_open_path()
        if path is None:
            return
        self._run(
            lambda: S.open_session(path),
            "This MasterSheet could not be read.",
            "Reading MasterSheet...",
            self._on_opened,
        )

    def _on_opened(self, session: S.MasterSheetSession) -> None:
        self._vm.attach(session)
        self._status.setText(f"Loaded {session.path.name}")
        self._render()
        self.changed.emit()

    # --- save ---------------------------------------------------------------------------

    def _save_clicked(self) -> None:
        if not self._vm.is_loaded or not self._vm.has_unsaved_changes or self._vm.has_invalid:
            return
        session = self._vm.session
        self._run(
            lambda: S.save(session),
            "The file could not be saved.",
            "Saving MasterSheet...",
            self._on_save_finished,
        )

    def _on_save_finished(self, result: S.SaveResult) -> None:
        self._report_save(result)
        self._render()

    def _save_as_clicked(self) -> None:
        if not self._vm.is_loaded or self._busy:
            return
        path = self._pick_save_path()
        if path is None:
            return
        self._start_save_as(path, allow_overwrite=False)

    def _start_save_as(self, path: Path, *, allow_overwrite: bool) -> None:
        session = self._vm.session
        self._run(
            lambda: S.save_as(session, path, allow_overwrite=allow_overwrite),
            "The file could not be saved.",
            "Saving MasterSheet...",
            lambda result: self._on_save_as_finished(path, result),
        )

    def _on_save_as_finished(self, path: Path, result: S.SaveResult) -> None:
        if not result.ok and result.code == S.ERR_DESTINATION_EXISTS:
            if self._ask_overwrite(path):
                self._start_save_as(path, allow_overwrite=True)
            return
        self._report_save(result)
        self._render()

    def _report_save(self, result: S.SaveResult) -> None:
        if result.ok:
            name = result.destination.name if result.destination else self._vm.source_name
            self._status.setText(f"Saved {result.saved_cells} cell(s) to {name}.")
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
        self._render()
        self.changed.emit()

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
            for index, row in enumerate(rows):
                self._row_numbers.append(row.row_number)
                for column_index, cell in enumerate(row.cells):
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
