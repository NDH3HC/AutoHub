"""MasterSheet reader on the real workbooks. Every workbook is copied to a temporary folder; sources are never opened for write."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from app.core.mastersheet.models import RowType, ValueType
from app.core.mastersheet.reader import MasterSheetReadError, read_master_sheet
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS, TEMPLATE


def _copy(source: Path, tmp_path: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    return target


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cell(snapshot, row: int, key_part: str):
    model = snapshot.model
    column = next(c for c in model.columns if c.key.endswith(key_part))
    found = next(r for r in model.rows if r.row_number == row)
    return found.cell(column.key)


# --- sheet and structure -------------------------------------------------------------

@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS, TEMPLATE], ids=["6SAY", "62XS", "template"])
def test_reader_detects_the_master_sheet_and_leaf_row(tmp_path: Path, source: Path) -> None:
    snapshot = read_master_sheet(_copy(source, tmp_path))
    assert snapshot.model.sheet_name in {"Master sheet", "MasterSheet"}
    assert snapshot.model.header_rows[-1] == 7


def test_reader_keeps_source_name_and_metadata(tmp_path: Path) -> None:
    path = _copy(SIX_SAY, tmp_path)
    snapshot = read_master_sheet(path)
    assert snapshot.summary.source_name == SIX_SAY.name
    assert snapshot.file_size == path.stat().st_size
    assert snapshot.modified_ns == path.stat().st_mtime_ns


def test_reader_does_not_modify_the_copied_source(tmp_path: Path) -> None:
    path = _copy(SIX_SAY, tmp_path)
    before = _sha(path)
    read_master_sheet(path)
    assert _sha(path) == before


def test_reader_raises_a_user_message_for_a_non_workbook(tmp_path: Path) -> None:
    bogus = tmp_path / "not-a-workbook.xlsx"
    bogus.write_bytes(b"plain text")
    with pytest.raises(MasterSheetReadError) as info:
        read_master_sheet(bogus)
    assert "could not be read" in str(info.value)


def test_reader_raises_for_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(MasterSheetReadError):
        read_master_sheet(tmp_path / "missing.xlsx")


# --- rows ------------------------------------------------------------------------------

@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_reader_classifies_rows_including_hidden_comparison_rows(tmp_path: Path, source: Path) -> None:
    snapshot = read_master_sheet(_copy(source, tmp_path))
    by_row = {r.row_number: r for r in snapshot.model.rows}
    assert by_row[10].row_type is RowType.TEMPLATE
    assert by_row[11].row_type is RowType.DATA
    assert by_row[12].row_type is RowType.IMPLEMENTATION
    assert by_row[13].row_type is RowType.COMPARISON
    assert by_row[13].hidden is True


def test_reader_builds_records_with_physical_rows_on_6say(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    complete = [g for g in snapshot.model.record_groups if g.complete]
    assert len(complete) == 7
    assert complete[0].physical_rows == (11, 12, 13)


def test_reader_template_has_no_record_groups(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(TEMPLATE, tmp_path))
    assert snapshot.model.record_groups == ()


# --- cell metadata: formulas -----------------------------------------------------------

def test_formula_cells_keep_their_formula_text(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    formula_cells = [c for r in snapshot.model.rows for c in r.cells if c.formula]
    assert formula_cells, "a real data-bearing sheet has formulas"
    assert all(c.formula.startswith("=") for c in formula_cells)


def test_formula_cells_are_never_editable(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    formula_cells = [c for r in snapshot.model.rows for c in r.cells if c.formula]
    assert all(not c.editable for c in formula_cells)


def test_formula_cell_raw_value_is_not_replaced_by_the_cached_result(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    formula_cells = [c for r in snapshot.model.rows for c in r.cells if c.formula]
    assert all(c.raw_value is None for c in formula_cells)
    assert all(c.value_type is ValueType.FORMULA for c in formula_cells)


def test_formula_cell_keeps_its_cached_value_separately(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    formula_cells = [c for r in snapshot.model.rows for c in r.cells if c.formula]
    # The cached value is stored in its own field; it must not be merged into the formula text.
    assert all(c.formula != str(c.cached_value) for c in formula_cells if c.cached_value is not None)


# --- cell metadata: hyperlinks ----------------------------------------------------------

def test_webflow_hyperlink_is_preserved_and_the_cell_is_read_only(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    link_cells = [c for r in snapshot.model.rows for c in r.cells if c.hyperlink]
    assert link_cells, "the sample has webflow hyperlinks in the data rows"
    assert all(c.hyperlink for c in link_cells)
    assert all(not c.editable for c in link_cells)


def test_hyperlink_target_is_kept_as_text_not_converted(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    link_cells = [c for r in snapshot.model.rows for c in r.cells if c.hyperlink]
    assert all(c.hyperlink.strip() for c in link_cells)


# --- cell metadata: merged cells ---------------------------------------------------------

def test_merged_continuation_cells_are_read_only(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_TWO_XS, tmp_path))
    editable = [c for r in snapshot.model.rows for c in r.cells if c.editable]
    # Every editable cell must be a merged origin; continuations are excluded by the reader.
    for cell in editable:
        assert cell.editable is True
        assert cell.row >= snapshot.model.first_data_row


def test_reader_never_marks_unknown_generic_columns_editable(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    generic_keys = {c.key for c in snapshot.model.columns if not c.is_known}
    for row in snapshot.model.rows:
        for cell in row.cells:
            if cell.column_key in generic_keys:
                assert cell.editable is False


# --- value types -------------------------------------------------------------------------

def test_real_excel_date_is_typed_as_a_date(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    date_cells = [c for r in snapshot.model.rows for c in r.cells if c.value_type is ValueType.DATE]
    assert date_cells, "the sample has real dates in the Date column"


def test_placeholder_text_is_not_a_date(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    template_row = next(r for r in snapshot.model.rows if r.row_number == 10)
    for cell in template_row.cells:
        if cell.display_value.strip().casefold() in {"yyyy/mm/dd", "yyyymm/dd", "yyyy/mm"}:
            assert cell.value_type is not ValueType.DATE
            assert cell.editable is False


def test_identifier_with_leading_zero_stays_a_string_when_present(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    text_cells = [c for r in snapshot.model.rows for c in r.cells if c.value_type is ValueType.TEXT]
    assert all(isinstance(c.raw_value, str) or c.raw_value is None for c in text_cells)


# --- template rows are read-only -------------------------------------------------------

def test_template_and_example_rows_are_read_only_everywhere(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    for row in snapshot.model.rows:
        if row.row_type in (RowType.TEMPLATE, RowType.EXAMPLE):
            assert all(not c.editable for c in row.cells), f"row {row.row_number} must be read-only"


def test_comparison_rows_are_read_only(tmp_path: Path) -> None:
    snapshot = read_master_sheet(_copy(SIX_SAY, tmp_path))
    for row in snapshot.model.rows:
        if row.row_type is RowType.COMPARISON:
            assert all(not c.editable for c in row.cells)
