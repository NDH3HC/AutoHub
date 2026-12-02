"""MasterSheet cell edit: one committed edit does work proportional to that cell, not to the grid.

Counts come from spies on the real page, view model and document. No wall-clock thresholds. Waits are bounded.
"""

from __future__ import annotations

import os
import shutil
from collections import Counter
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from app.core.mastersheet import document as D
from app.core.mastersheet import values as VAL
from app.mastersheet import pages as P
from app.mastersheet import view_model as VM
from app.mastersheet.pages import MasterSheetPage
from app.mastersheet.view_model import MasterSheetViewModel
from tests.test_mastersheet_detection import SIX_SAY

_WAIT_MS = 20_000
_NEW_VALUE = "EDIT-RESPONSIVE"


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _pump_until(qapp, predicate, timeout_ms: int = _WAIT_MS) -> bool:  # noqa: ANN001
    loop = QEventLoop()
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(timeout_ms)
    ticker = QTimer()
    ticker.setInterval(5)
    ticker.timeout.connect(lambda: loop.quit() if predicate() else None)
    ticker.start()
    try:
        loop.exec()
    finally:
        ticker.stop()
        deadline.stop()
    return predicate()


def _open(qapp, page: MasterSheetPage, tmp_path: Path) -> None:
    if not SIX_SAY.exists():
        pytest.skip(f"{SIX_SAY.name} is not present")
    target = tmp_path / SIX_SAY.name
    shutil.copyfile(SIX_SAY, target)
    page._pick_open_path = lambda: target
    page._choose_file()
    assert _pump_until(qapp, lambda: not page.is_busy), "open did not finish"


def _project(page: MasterSheetPage) -> tuple[int, int]:
    document = page.view_model.session.document
    return next(k for k, s in document.cells.items() if s.column_key.endswith("|project name"))


def _item(page: MasterSheetPage, address: tuple[int, int]):
    return page.table.item(page._table_row_of[address[0]], page._table_col_of[address[1]])


class _Spy:
    """Counts calls to named methods on the real classes for the duration of one test."""

    def __init__(self, monkeypatch) -> None:
        self._monkeypatch = monkeypatch
        self.calls: Counter[str] = Counter()

    def watch(self, owner, name: str, label: str | None = None) -> None:
        original = getattr(owner, name)
        key = label or name

        def counted(*args, **kwargs):  # noqa: ANN002, ANN003
            self.calls[key] += 1
            return original(*args, **kwargs)

        self._monkeypatch.setattr(owner, name, counted)


@pytest.fixture
def spy(monkeypatch):
    return _Spy(monkeypatch)


def _watch_edit_path(spy: _Spy) -> None:
    spy.watch(P.MasterSheetPage, "_on_item_changed", "page.on_item_changed")
    spy.watch(P.MasterSheetPage, "_render", "page.render")
    spy.watch(P.MasterSheetPage, "_apply_search", "page.apply_search")
    spy.watch(P.MasterSheetPage, "_update_buttons", "page.update_buttons")
    spy.watch(VM.MasterSheetViewModel, "edit", "vm.edit")
    spy.watch(VM.MasterSheetViewModel, "rows", "vm.rows")
    spy.watch(VM.MasterSheetViewModel, "headers", "vm.headers")
    spy.watch(VM.MasterSheetViewModel, "matching_rows", "vm.matching_rows")
    spy.watch(VM.MasterSheetViewModel, "row_matches", "vm.row_matches")
    spy.watch(D.MasterSheetDocument, "edit", "doc.edit")
    spy.watch(D.MasterSheetDocument, "revert", "doc.revert")
    spy.watch(D, "normalize_edit", "values.normalize_edit")


def _commit(page: MasterSheetPage, address: tuple[int, int], text: str) -> None:
    item = _item(page, address)
    item.setText(text)


def test_one_committed_edit_calls_the_document_edit_once(qapp, tmp_path: Path, spy) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        _watch_edit_path(spy)
        _commit(page, address, _NEW_VALUE)

        assert spy.calls["vm.edit"] == 1
        assert spy.calls["doc.edit"] == 1
        assert spy.calls["page.on_item_changed"] == 1, "a committed edit must enter the handler once"
    finally:
        page.deleteLater()


def test_one_edit_does_not_render_or_rebuild_the_grid(qapp, tmp_path: Path, spy) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        _watch_edit_path(spy)
        _commit(page, address, _NEW_VALUE)

        assert spy.calls["page.render"] == 0, "a cell edit must not run the full table render"
        assert spy.calls["vm.rows"] == 0, "a cell edit must not build every row view"
        assert spy.calls["vm.headers"] == 0
        assert spy.calls["page.apply_search"] == 0
    finally:
        page.deleteLater()


def test_one_edit_does_not_resize_columns_or_rows(qapp, tmp_path: Path, monkeypatch) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        resizes: list[str] = []
        table = page.table
        for name in ("resizeColumnsToContents", "resizeRowsToContents", "resizeColumnToContents", "resizeRowToContents"):
            original = getattr(table, name)
            monkeypatch.setattr(table, name, lambda *a, _n=name, _o=original, **k: (resizes.append(_n), _o(*a, **k))[1])
        _commit(page, address, _NEW_VALUE)
        assert resizes == []
    finally:
        page.deleteLater()


def test_one_edit_touches_only_the_target_cell_state(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        document = page.view_model.session.document
        before = {addr: (s.current_value, s.dirty, s.invalid) for addr, s in document.cells.items()}

        _commit(page, address, _NEW_VALUE)

        after = {addr: (s.current_value, s.dirty, s.invalid) for addr, s in document.cells.items()}
        changed = {addr for addr in before if before[addr] != after[addr]}
        assert changed == {address}, "only the edited cell may change state"
        assert document.dirty_count == 1
        assert document.dirty_addresses == frozenset({address})
    finally:
        page.deleteLater()


def test_dirty_count_is_read_from_the_index_not_a_scan(qapp, tmp_path: Path, monkeypatch) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        document = page.view_model.session.document
        scans: list[int] = []
        original_cells = document.cells

        class Counting(dict):
            def values(self):  # noqa: ANN202
                scans.append(1)
                return original_cells.values()

            def items(self):  # noqa: ANN202
                scans.append(1)
                return original_cells.items()

        monkeypatch.setattr(document, "cells", Counting(original_cells))
        _commit(page, address, _NEW_VALUE)
        assert page.view_model.dirty_count == 1
        assert document.has_invalid is False
        assert scans == [], "dirty count and invalid check must not scan every cell"
    finally:
        page.deleteLater()


def test_reverting_to_the_original_clears_dirty_state_and_styling(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        state = page.view_model.session.document.cells[address]
        shown_before_edit = _item(page, address).text()
        original_value = state.original_value
        _commit(page, address, _NEW_VALUE)
        assert page.view_model.dirty_count == 1

        # Revert with the typed original; the grid shows the reader's display text, as the full render does.
        _commit(page, address, str(original_value))

        assert page.view_model.dirty_count == 0
        item = _item(page, address)
        assert item.text() == shown_before_edit
        assert item.background().style() == P.QBrush().style(), "a reverted cell must lose its dirty brush"
        assert item.background().style() == P.QBrush().style(), "a reverted cell must lose its dirty brush"
    finally:
        page.deleteLater()


def test_invalid_edit_validates_only_the_target_cell(qapp, tmp_path: Path, spy) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        document = page.view_model.session.document
        stored_before = document.cells[address].current_value
        _watch_edit_path(spy)
        _commit(page, address, "yyyy/mm/dd")

        assert spy.calls["values.normalize_edit"] == 1, "a rejected edit validates only the edited value"
        assert spy.calls["vm.edit"] == 1
        assert document.cells[address].invalid is True
        assert document.has_invalid is True
        assert document.cells[address].current_value == stored_before, "a rejected edit must not change the stored value"
        assert document.dirty_count == 0
        assert _item(page, address).toolTip() != ""
        assert spy.calls["page.render"] == 0, "a rejected edit must not rebuild the grid"
    finally:
        page.deleteLater()


def test_save_button_and_modified_count_update_once_per_commit(qapp, tmp_path: Path, spy) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        _watch_edit_path(spy)
        _commit(page, address, _NEW_VALUE)

        assert spy.calls["page.update_buttons"] == 1
        assert page.save_button.isEnabled() is True
        assert "Modified: 1 cells" in page._modified.text()
    finally:
        page.deleteLater()


def test_search_empty_does_no_filter_work(qapp, tmp_path: Path, spy) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        _watch_edit_path(spy)
        assert page.search_box.text() == ""

        _commit(page, address, _NEW_VALUE)

        assert spy.calls["vm.row_matches"] == 0
        assert spy.calls["vm.matching_rows"] == 0
    finally:
        page.deleteLater()


def test_search_active_reevaluates_only_the_edited_row(qapp, tmp_path: Path, spy) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        page.search_box.setText("Honda")
        _watch_edit_path(spy)
        _commit(page, address, _NEW_VALUE)

        assert spy.calls["vm.row_matches"] == 1
        assert spy.calls["vm.matching_rows"] == 0
    finally:
        page.deleteLater()


def test_selection_and_scroll_position_survive_an_edit(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    page.resize(800, 600)
    page.show()
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        item = _item(page, address)
        page.table.setCurrentItem(item)
        page.table.scrollToBottom()
        qapp.processEvents()
        selected = page.table.currentItem()
        scroll = page.table.verticalScrollBar().value()

        _commit(page, address, _NEW_VALUE)
        qapp.processEvents()

        assert page.table.currentItem() is selected
        assert page.table.verticalScrollBar().value() == scroll
    finally:
        page.close()
        page.deleteLater()


def test_original_excel_coordinate_is_unchanged_by_an_edit(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        state = page.view_model.session.document.cells[address]
        coordinate_before = state.coordinate
        item = _item(page, address)
        row_before = item.data(P._ROW_ROLE)
        col_before = item.data(P._COL_ROLE)

        _commit(page, address, _NEW_VALUE)

        assert state.coordinate == coordinate_before
        assert _item(page, address).data(P._ROW_ROLE) == row_before
        assert _item(page, address).data(P._COL_ROLE) == col_before
    finally:
        page.deleteLater()


def test_edit_then_filter_then_save_writes_the_edited_cell(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        address = _project(page)
        _commit(page, address, _NEW_VALUE)
        page.search_box.setText("no-such-text-anywhere-xyz")
        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)

        from app.core.mastersheet.reader import read_master_sheet

        saved = read_master_sheet(tmp_path / SIX_SAY.name)
        raw = next(c.raw_value for row in saved.model.rows for c in row.cells if (c.row, c.column) == address)
        assert raw == _NEW_VALUE
    finally:
        page.deleteLater()


def test_read_only_rows_and_formula_cells_stay_protected(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open(qapp, page, tmp_path)
        document = page.view_model.session.document
        before = {addr: (s.current_value, s.dirty) for addr, s in document.cells.items()}

        read_only = [r for r in document.model.rows if r.row_type.value in ("TEMPLATE", "EXAMPLE")]
        assert read_only, "the sample must contain template or example rows to check protection"
        target_column = next(iter(document.cells))[1]
        for row in read_only:
            result = document._rejection(row.row_number, target_column)
            assert result is not None, "template and example rows must reject edits"

        formula = next(
            (c for r in document.model.rows for c in r.cells if c.formula),
            None,
        )
        if formula is not None:
            assert document._rejection(formula.row, formula.column) is not None

        assert before == {addr: (s.current_value, s.dirty) for addr, s in document.cells.items()}, \
            "protection checks must not change document state"
    finally:
        page.deleteLater()
