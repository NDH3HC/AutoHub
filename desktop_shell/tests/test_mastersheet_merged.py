"""Merged-cell metadata: non-merged, origin and continuation cells, and continuation edit rejection.

Real workbooks are copied to a temporary folder first.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.core.mastersheet import document as D
from app.core.mastersheet.document import MasterSheetDocument
from app.core.mastersheet.models import MasterSheetCell, RowType
from app.core.mastersheet.reader import read_master_sheet
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS


def _copy(source: Path, tmp_path: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    return target


def _all_cells(snapshot):
    return [c for r in snapshot.model.rows for c in r.cells]


def _find_continuation(snapshot) -> MasterSheetCell | None:
    return next((c for c in _all_cells(snapshot) if c.is_merged_continuation), None)


# --- model defaults ----------------------------------------------------------------

def test_default_cell_is_not_merged() -> None:
    cell = MasterSheetCell(row=11, column=5, column_key="k", raw_value="x", display_value="x")
    assert cell.is_merged_origin is False
    assert cell.is_merged_continuation is False
    assert cell.merged_range is None
    assert cell.merged_origin_coordinate is None


# --- reader metadata on real workbooks ----------------------------------------------

@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_non_merged_cells_are_neither_origin_nor_continuation(tmp_path: Path, source: Path) -> None:
    snapshot = read_master_sheet(_copy(source, tmp_path))
    plain = [c for c in _all_cells(snapshot) if c.merged_range is None]
    assert plain, "the sheet has ordinary cells"
    assert all(not c.is_merged_origin and not c.is_merged_continuation for c in plain)
    assert all(c.merged_origin_coordinate is None for c in plain)


@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_real_workbooks_have_no_merged_cells_inside_data_rows(tmp_path: Path, source: Path) -> None:
    # Measured: all merges in these samples are header and title merges, none inside a data row.
    snapshot = read_master_sheet(_copy(source, tmp_path))
    data_rows = [r for r in snapshot.model.rows if r.row_type in (RowType.DATA, RowType.IMPLEMENTATION, RowType.COMPARISON)]
    merged_in_data = [c for r in data_rows for c in r.cells if c.merged_range is not None]
    assert merged_in_data == []


def test_merged_origin_points_to_itself_on_a_synthetic_merge() -> None:
    # A merged origin must reference itself; checked on a synthetic cell so the rule is proven without a sample merge.
    origin = MasterSheetCell(
        row=11,
        column=5,
        column_key="k",
        raw_value="x",
        display_value="x",
        merged_range="E11:F11",
        merged_origin_coordinate="E11",
        is_merged_origin=True,
    )
    assert origin.merged_origin_coordinate == origin.coordinate
    assert origin.is_merged_origin and not origin.is_merged_continuation


@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_continuation_references_its_origin_when_present(tmp_path: Path, source: Path) -> None:
    snapshot = read_master_sheet(_copy(source, tmp_path))
    continuation = _find_continuation(snapshot)
    if continuation is None:
        pytest.skip("this workbook has no merged continuation inside a data row")
    assert continuation.is_merged_origin is False
    assert continuation.merged_origin_coordinate != continuation.coordinate
    assert continuation.merged_range is not None


@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_no_merged_continuation_is_ever_editable(tmp_path: Path, source: Path) -> None:
    snapshot = read_master_sheet(_copy(source, tmp_path))
    assert all(not c.editable for c in _all_cells(snapshot) if c.is_merged_continuation)


# --- document rejection -----------------------------------------------------------------

@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_editing_a_continuation_is_rejected_with_its_specific_code(tmp_path: Path, source: Path) -> None:
    snapshot = read_master_sheet(_copy(source, tmp_path))
    continuation = _find_continuation(snapshot)
    if continuation is None:
        pytest.skip("this workbook has no merged continuation inside a data row")
    document = MasterSheetDocument.from_snapshot(snapshot)
    result = document.edit(continuation.row, continuation.column, "X")
    assert not result.ok
    assert result.error_code == D.ERR_CONTINUATION == "MERGED_CONTINUATION_READ_ONLY"
    assert continuation.merged_origin_coordinate in result.reason
    assert document.is_dirty is False


def test_continuation_rejection_is_not_reported_as_unknown_cell(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_TWO_XS, tmp_path))
    continuation = _find_continuation(snapshot)
    if continuation is None:
        pytest.skip("this workbook has no merged continuation inside a data row")
    document = MasterSheetDocument.from_snapshot(snapshot)
    result = document.edit(continuation.row, continuation.column, "X")
    assert result.error_code != D.ERR_NOT_FOUND


def _synthetic_merged_workbook(path: Path) -> Path:
    """A small MasterSheet-shaped workbook with one real merge inside a REQ data row. Written to a temp path only."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Master sheet"
    ws.cell(row=1, column=1, value="Title")
    ws.cell(row=5, column=1, value="General info")
    headers = ["No.", "Date", "Requirement or Implementation?", "Project name", "Project No",
               "SOP", "Customer Event Purpose", "Webflow No. with Link", "DWG NO. (I14229_numCompID_CA)",
               "Bosch SW part No./Container No.", "Variant info"]
    for offset, text in enumerate(headers):
        ws.cell(row=7, column=2 + offset, value=text)
    # The mark sits in the "Requirement or Implementation?" column, which is column 4 in this header order.
    ws.cell(row=8, column=2, value=1)
    ws.cell(row=8, column=4, value="REQ")
    ws.merge_cells(start_row=8, start_column=6, end_row=8, end_column=7)
    ws.cell(row=8, column=6, value="MERGED-ORIGIN")
    ws.cell(row=9, column=4, value="IMPL")
    ws.cell(row=10, column=4, value="CMP")
    wb.save(path)
    wb.close()
    return path


def test_synthetic_data_row_continuation_is_rejected_with_its_specific_code(tmp_path: Path) -> None:
    path = _synthetic_merged_workbook(tmp_path / "synthetic_merge.xlsx")
    snapshot = read_master_sheet(path)
    continuation = next((c for c in _all_cells(snapshot) if c.is_merged_continuation), None)
    assert continuation is not None, "the synthetic workbook has a continuation inside the REQ row"
    assert continuation.merged_origin_coordinate == "F8"
    document = MasterSheetDocument.from_snapshot(snapshot)
    result = document.edit(continuation.row, continuation.column, "X")
    assert not result.ok
    assert result.error_code == "MERGED_CONTINUATION_READ_ONLY"
    assert "F8" in result.reason
    assert document.is_dirty is False


def test_formula_rule_still_takes_precedence_over_continuation(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    document = MasterSheetDocument.from_snapshot(snapshot)
    row = next(r for r in snapshot.model.rows if r.row_type is RowType.DATA)
    formula_cell = next((c for c in row.cells if c.formula), None)
    if formula_cell is None:
        pytest.skip("no formula cell in the first data row")
    result = document.edit(formula_cell.row, formula_cell.column, "X")
    assert result.error_code == D.ERR_FORMULA
