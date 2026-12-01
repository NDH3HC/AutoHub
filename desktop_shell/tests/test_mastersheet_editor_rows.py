"""Editor dataset: one row per REQ record; reference, IMPL and CMP rows and structural columns stay in the model only.

Physical Excel coordinates, record groups, dirty state, and saved non-record cells must be unchanged.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.core.mastersheet import save_service as S
from app.core.mastersheet.models import RowType
from app.core.mastersheet.reader import read_master_sheet
from app.mastersheet.view_model import MasterSheetViewModel
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS

REFERENCE_TYPES = (RowType.TEMPLATE, RowType.EXAMPLE)
HIDDEN_PROJECT_TYPES = (RowType.IMPLEMENTATION, RowType.COMPARISON)
HIDDEN_COLUMN_KEYS = ("|← past project reference", "general info|no.", "general info|requirement or implementation?")
SAMPLES = [SIX_SAY, SIX_TWO_XS]


def _open(source: Path, tmp_path: Path) -> MasterSheetViewModel:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    vm = MasterSheetViewModel()
    vm.attach(S.open_session(target))
    return vm


def _reference_cells(model) -> list[tuple]:
    return [
        (row.row_number, cell.column, cell.raw_value, cell.formula, cell.number_format)
        for row in model.rows
        if row.row_type in REFERENCE_TYPES
        for cell in row.cells
    ]


def _non_record_cells(model) -> dict:
    """Every cell outside REQ rows, plus hidden structural columns on REQ rows."""
    hidden = {c.index for c in model.columns if c.key in HIDDEN_COLUMN_KEYS}
    return {
        (row.row_number, cell.column): (cell.raw_value, cell.formula, cell.number_format)
        for row in model.rows
        for cell in row.cells
        if row.row_type is not RowType.DATA or cell.column in hidden
    }


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_only_req_records_are_displayed_and_hidden_rows_stay_in_model(source, tmp_path):
    vm = _open(source, tmp_path)
    model_rows = vm.session.document.model.rows
    reference = {r.row_number for r in model_rows if r.row_type in REFERENCE_TYPES}
    hidden = {r.row_number for r in model_rows if r.row_type in HIDDEN_PROJECT_TYPES}
    record = {r.row_number for r in model_rows if r.row_type is RowType.DATA}
    shown = {r.row_number for r in vm.rows()}

    assert {r.row_type for r in model_rows if r.row_number in reference} == set(REFERENCE_TYPES)
    assert reference and not (reference & shown)
    assert hidden and not (hidden & shown)
    assert shown == record
    assert vm.record_count == len(record)
    assert min(shown) == 11


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_structural_columns_are_hidden_but_kept_in_model(source, tmp_path):
    vm = _open(source, tmp_path)
    model_keys = {c.key for c in vm.session.document.model.columns}
    assert set(HIDDEN_COLUMN_KEYS) <= model_keys
    headers = vm.headers()
    assert "General info / No." not in headers
    assert "General info / Requirement or Implementation?" not in headers
    assert "← Past project Reference" not in headers
    assert "General info / Date" in headers
    assert "General info / Project name" in headers
    assert "General info / Project No" in headers
    for view in vm.rows():
        assert len(view.cells) == len(headers)


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_hidden_column_values_do_not_match_search(source, tmp_path):
    vm = _open(source, tmp_path)
    model = vm.session.document.model
    hidden = {c.index for c in model.columns if c.key in HIDDEN_COLUMN_KEYS}
    for row in model.rows:
        if row.row_type is not RowType.DATA:
            continue
        for cell in row.cells:
            if cell.column not in hidden or cell.raw_value in (None, ""):
                continue
            needle = str(cell.raw_value)
            visible_text = {c.text for view in vm.rows() if view.row_number == row.row_number for c in view.cells}
            if any(needle in text for text in visible_text):
                continue
            matches = vm.matching_rows(needle) or frozenset()
            assert row.row_number not in matches
            return
    pytest.skip("no hidden structural value is free of visible matches in this sample")


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_displayed_rows_keep_physical_coordinates(source, tmp_path):
    vm = _open(source, tmp_path)
    for view in vm.rows():
        assert all(cell.row == view.row_number for cell in view.cells)


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_search_never_matches_reference_rows(source, tmp_path):
    vm = _open(source, tmp_path)
    reference = {r.row_number for r in vm.session.document.model.rows if r.row_type in REFERENCE_TYPES}
    for needle in ("62XS Example", "66VT Example", "Template", "Example"):
        matches = vm.matching_rows(needle)
        assert matches is not None and not (matches & reference)


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_reference_rows_never_dirty_and_survive_save(source, tmp_path):
    vm = _open(source, tmp_path)
    before = _reference_cells(vm.session.document.model)
    non_record_before = _non_record_cells(vm.session.document.model)
    target_row = target_col = None
    for view in vm.rows():
        for cell in view.cells:
            if cell.editable and vm.edit(view.row_number, cell.column, "RT-EDITOR").ok:
                target_row, target_col = view.row_number, cell.column
                break
        if target_row is not None:
            break
    if target_row is None:
        pytest.skip("no editable cell accepts a value in this sample")

    assert vm.dirty_count == 1
    reference_rows = {row for row, *_ in before}
    assert all(state.address[0] not in reference_rows for state in vm.session.document.dirty_cells)

    result = vm.save()
    assert result.ok

    reopened = read_master_sheet(vm.source_path).model
    saved_value = {(r.row_number, c.column): c.raw_value for r in reopened.rows for c in r.cells}
    assert saved_value[(target_row, target_col)] == "RT-EDITOR"
    assert _reference_cells(reopened) == before
    non_record_after = _non_record_cells(reopened)
    assert non_record_after == non_record_before
