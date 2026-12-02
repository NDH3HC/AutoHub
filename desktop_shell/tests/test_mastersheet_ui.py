"""MasterSheet page behavior: open, read-only rules, edit and dirty state, save, Save As, search, and leave guard.

File jobs run through a synchronous pool stand-in so each action completes before the assertion.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QLabel

from app.core.mastersheet import save_service as S
from app.core.mastersheet.models import RowType
from app.core.mastersheet.reader import read_master_sheet
from app.jobs import office_job as office_job_module
from app.mastersheet import pages as pages_module
from app.mastersheet.pages import MasterSheetPage
from app.mastersheet.view_model import MasterSheetViewModel
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS, TEMPLATE
from tests.test_mastersheet_merged import _all_cells


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


class _SyncPool:
    def start(self, worker) -> None:  # noqa: ANN001 - runs the job on the calling thread
        worker.run()


class _SyncPoolModule:
    @staticmethod
    def globalInstance() -> _SyncPool:
        return _SyncPool()


@pytest.fixture(autouse=True)
def sync_pool(monkeypatch):
    monkeypatch.setattr(office_job_module, "QThreadPool", _SyncPoolModule)


@pytest.fixture
def page(qapp):
    return MasterSheetPage(MasterSheetViewModel())


def _require(sample: Path) -> Path:
    if not sample.exists():
        pytest.skip(f"{sample.name} is not present")
    return sample


def _copy(sample: Path, tmp_path: Path) -> Path:
    target = tmp_path / sample.name
    shutil.copyfile(_require(sample), target)
    return target


def _open(page: MasterSheetPage, monkeypatch, path: Path) -> None:
    monkeypatch.setattr(page, "_pick_open_path", lambda: path)
    page._choose_file()


def _editable_positions(vm: MasterSheetViewModel):
    for table_row, row in enumerate(vm.rows()):
        for table_col, cell in enumerate(row.cells):
            if cell.editable:
                yield table_row, table_col, row.row_number, cell.column


def _text_edit_position(vm: MasterSheetViewModel):
    document = vm.session.document
    for table_row, table_col, row, column in _editable_positions(vm):
        result = document.edit(row, column, "RT-UI")
        document.revert(row, column)
        if result.ok:
            return table_row, table_col, row, column
    pytest.skip("no text cell accepts a new value in this sample")


def _label(page: MasterSheetPage, name: str) -> str:
    return page.findChild(QLabel, name).text()


def _edit(page: MasterSheetPage, table_row: int, table_col: int, text: str) -> None:
    page.table.item(table_row, table_col).setText(text)


def test_open_shows_dynamic_headers_and_hides_header_rows(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    assert page.table.columnCount() > 0
    assert page.table.rowCount() > 0
    row_types = {row.row_type.lower() for row in page.view_model.rows()}
    assert "header" not in row_types and "empty" not in row_types
    assert SIX_SAY.name in _label(page, "masterSheetSource")
    assert page.view_model.source_name == SIX_SAY.name
    assert page.save_button.isEnabled() is False
    assert page.save_as_button.isEnabled() is True


def test_template_is_read_only(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(TEMPLATE, tmp_path))
    assert list(_editable_positions(page.view_model)) == []
    assert page.save_button.isEnabled() is False


def test_edit_marks_cell_dirty_and_enables_save(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    table_row, table_col, _row, _col = _text_edit_position(page.view_model)
    _edit(page, table_row, table_col, "RT-UI")
    assert page.view_model.dirty_count == 1
    assert "1 cells" in _label(page, "masterSheetModified")
    assert page.save_button.isEnabled() is True
    item = page.table.item(table_row, table_col)
    assert item.background().color().name() == "#fff3cd"


def test_save_writes_file_and_clears_modified(page, monkeypatch, tmp_path):
    source = _copy(SIX_SAY, tmp_path)
    _open(page, monkeypatch, source)
    table_row, table_col, row, column = _text_edit_position(page.view_model)
    _edit(page, table_row, table_col, "RT-UI")

    page.save_button.click()

    assert page.view_model.dirty_count == 0
    assert page.save_button.isEnabled() is False
    saved = read_master_sheet(source).model
    value = {(c.row, c.column): c.raw_value for r in saved.rows for c in r.cells}[(row, column)]
    assert value == "RT-UI"
    assert "Saved" in page.status_text


def test_search_filters_rows_without_changing_coordinates(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    all_rows = page.visible_row_numbers()
    table_row, table_col, row, column = _text_edit_position(page.view_model)
    needle_text = page.table.item(table_row, table_col).text().strip()
    page.search_box.setText(needle_text or "zz-no-match-zz")
    assert set(page.visible_row_numbers()) <= set(all_rows)
    _edit(page, table_row, table_col, "RT-UI")
    state = page.view_model.session.document.state(row, column)
    assert state is not None and state.dirty is True
    assert state.address == (row, column)


def test_search_with_no_match_hides_all_rows(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    page.search_box.setText("zz-no-such-value-zz")
    assert page.visible_row_numbers() == ()
    page.search_box.setText("")
    assert len(page.visible_row_numbers()) == page.table.rowCount()


def test_leave_cancel_keeps_changes(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    table_row, table_col, _row, _col = _text_edit_position(page.view_model)
    _edit(page, table_row, table_col, "RT-UI")
    monkeypatch.setattr(page, "_ask_unsaved", lambda: "cancel")
    assert page.confirm_leave() is False
    assert page.view_model.dirty_count == 1


def test_leave_discard_reverts_changes(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    table_row, table_col, _row, _col = _text_edit_position(page.view_model)
    _edit(page, table_row, table_col, "RT-UI")
    monkeypatch.setattr(page, "_ask_unsaved", lambda: "discard")
    assert page.confirm_leave() is True
    assert page.view_model.dirty_count == 0


def test_leave_save_starts_save_and_blocks_leave(page, monkeypatch, tmp_path):
    copied = _copy(SIX_SAY, tmp_path)
    _open(page, monkeypatch, copied)
    table_row, table_col, _row, _col = _text_edit_position(page.view_model)
    _edit(page, table_row, table_col, "RT-SAVE-LEAVE")
    monkeypatch.setattr(page, "_ask_unsaved", lambda: "save")
    # Save runs through the synchronous pool, so it finishes inside this call.
    assert page.confirm_leave() is False
    assert page.view_model.dirty_count == 0
    reopened = read_master_sheet(copied)
    assert any(c.raw_value == "RT-SAVE-LEAVE" for c in _all_cells(reopened))


def test_save_as_new_file_retargets_session(page, monkeypatch, tmp_path):
    source = _copy(SIX_SAY, tmp_path)
    _open(page, monkeypatch, source)
    table_row, table_col, _row, _col = _text_edit_position(page.view_model)
    _edit(page, table_row, table_col, "RT-UI")
    target = tmp_path / "copy_as.xlsx"
    monkeypatch.setattr(page, "_pick_save_path", lambda: target)
    page.save_as_button.click()
    assert target.exists()
    assert page.view_model.dirty_count == 0
    assert page.view_model.source_name == "copy_as.xlsx"


def test_save_as_existing_file_asks_before_replacing(page, monkeypatch, tmp_path):
    source = _copy(SIX_SAY, tmp_path)
    _open(page, monkeypatch, source)
    table_row, table_col, _row, _col = _text_edit_position(page.view_model)
    _edit(page, table_row, table_col, "RT-UI")
    existing = tmp_path / "existing.xlsx"
    shutil.copyfile(_require(SIX_TWO_XS), existing)
    asked: list[Path] = []
    monkeypatch.setattr(page, "_pick_save_path", lambda: existing)
    monkeypatch.setattr(page, "_ask_overwrite", lambda path: asked.append(path) or False)
    page.save_as_button.click()
    assert asked == [existing]
    assert page.view_model.dirty_count == 1


def test_open_failure_shows_reason_and_keeps_document(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"not a workbook")
    _open(page, monkeypatch, broken)
    assert page.status_text
    assert page.view_model.source_name == SIX_SAY.name


def test_example_and_template_rows_are_not_displayed(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    assert page.table.verticalHeader().isHidden()
    headers = [page.table.horizontalHeaderItem(c).text() for c in range(page.table.columnCount())]
    assert "General info / Requirement or Implementation?" not in headers
    assert "General info / No." not in headers
    texts = {page.table.item(r, c).text() for r in range(page.table.rowCount()) for c in range(page.table.columnCount()) if page.table.item(r, c)}
    assert not texts & {"62XS Example", "66VT Example", "Template"}
    record_rows = [r for r in page.view_model.session.document.model.rows if r.row_type is RowType.DATA]
    assert page.table.rowCount() == len(record_rows)
    assert _label(page, "masterSheetRecords") == f"Records: {len(record_rows)}"


def test_search_never_matches_example_or_template_rows(page, monkeypatch, tmp_path):
    _open(page, monkeypatch, _copy(SIX_SAY, tmp_path))
    for needle in ("62XS Example", "66VT Example", "Template"):
        page.search_box.setText(needle)
        assert page.visible_row_numbers() == ()
    page.search_box.setText("")
    assert len(page.visible_row_numbers()) == page.table.rowCount()


def test_navigation_has_single_mastersheet_entry(qapp):
    from app.testing.module import build_test_module

    module = build_test_module(lambda *_args: None)
    keys = [entry.key for entry in module.navigation]
    assert keys.count("mastersheet") == 1
