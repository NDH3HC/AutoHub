"""Editable document state and edit rules. Real workbooks are copied to a temporary folder before any read."""

from __future__ import annotations

import datetime as dt
import hashlib
import shutil
from pathlib import Path

import pytest

from app.core.mastersheet import document as D
from app.core.mastersheet.document import MasterSheetDocument
from app.core.mastersheet.models import RowType, ValueType
from app.core.mastersheet.reader import read_master_sheet
from app.core.mastersheet.values import normalize_edit, values_equal
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS, TEMPLATE


def _copy(source: Path, tmp_path: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    return target


def _document(source: Path, tmp_path: Path) -> MasterSheetDocument:
    return MasterSheetDocument.from_snapshot(read_master_sheet(_copy(source, tmp_path)))


def _cell(document: MasterSheetDocument, row_number: int, predicate):
    row = next(r for r in document.model.rows if r.row_number == row_number)
    return next(c for c in row.cells if predicate(c))


def _first_editable(document: MasterSheetDocument):
    return next(iter(sorted(document.cells)))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- initial state -----------------------------------------------------------------

@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_initial_state_is_clean_and_original_equals_current(tmp_path: Path, source: Path) -> None:
    document = _document(source, tmp_path)
    assert document.cells, "the real workbook has editable cells"
    assert all(not state.dirty for state in document.cells.values())
    assert all(values_equal(s.original_value, s.current_value) for s in document.cells.values())
    assert document.is_dirty is False
    assert document.dirty_cells == ()


def test_template_has_no_editable_state(tmp_path: Path) -> None:
    document = _document(TEMPLATE, tmp_path)
    assert document.cells == {}
    assert document.is_dirty is False


def test_original_value_is_the_typed_value_not_the_display_string(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    date_state = next(s for s in document.cells.values() if s.value_type is ValueType.DATE)
    assert isinstance(date_state.original_value, dt.datetime)


# --- editing a literal cell ---------------------------------------------------------

def test_editing_a_text_cell_sets_current_and_dirty_and_keeps_original(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address = next(k for k, s in document.cells.items() if s.column_key.endswith("|project name"))
    state = document.cells[address]
    original = state.original_value

    result = document.edit(address[0], address[1], "NEW-PROJECT")

    assert result.ok and result.changed
    assert state.current_value == "NEW-PROJECT"
    assert state.original_value == original
    assert state.dirty is True
    assert document.is_dirty is True
    assert state in document.dirty_cells


def test_edit_keeps_the_source_coordinate_and_group_identity(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address, state = next(iter(document.cells.items()))
    before = (state.coordinate, state.address, state.column_key)
    document.edit(address[0], address[1], "X")
    assert (state.coordinate, state.address, state.column_key) == before


def test_editing_an_identifier_keeps_leading_zeros(tmp_path: Path) -> None:
    result = normalize_edit("0012", ValueType.TEXT)
    assert result.ok and result.value == "0012"


def test_text_edit_preserves_letters_hyphens_and_suffixes() -> None:
    result = normalize_edit("37820-62X-MD10-M6", ValueType.TEXT)
    assert result.ok and result.value == "37820-62X-MD10-M6"


def test_numeric_text_is_not_converted_into_a_number_for_a_text_cell() -> None:
    result = normalize_edit("0012", ValueType.TEXT)
    assert isinstance(result.value, str)


def test_a_number_entered_in_a_text_cell_is_rejected_not_coerced() -> None:
    result = normalize_edit(12, ValueType.TEXT)
    assert not result.ok and result.error_code == "TYPE_MISMATCH"


@pytest.mark.parametrize("text", ["nan", "NaN", "inf", "-inf", "Infinity", "1e400"])
def test_nan_and_infinity_text_is_rejected_for_a_number_cell(text: str) -> None:
    result = normalize_edit(text, ValueType.NUMBER)
    assert not result.ok and result.error_code == "INVALID_NUMBER"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nan_and_infinity_numbers_are_rejected_for_a_number_cell(value: float) -> None:
    result = normalize_edit(value, ValueType.NUMBER)
    assert not result.ok and result.error_code == "INVALID_NUMBER"


def test_finite_numbers_are_still_accepted_for_a_number_cell() -> None:
    assert normalize_edit("12", ValueType.NUMBER).value == 12
    assert normalize_edit("0.5", ValueType.NUMBER).value == 0.5
    assert normalize_edit(3.25, ValueType.NUMBER).value == 3.25


def test_nan_text_is_still_ordinary_text_for_a_text_cell() -> None:
    result = normalize_edit("nan", ValueType.TEXT)
    assert result.ok and result.value == "nan"


def test_rejected_non_finite_edit_does_not_become_a_dirty_change(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address, state = next((k, s) for k, s in document.cells.items() if s.value_type is ValueType.TEXT)
    original = state.original_value
    state.value_type = ValueType.NUMBER  # exercise the number rule on a real, editable address
    result = document.edit(address[0], address[1], float("inf"))
    assert not result.ok
    assert state.dirty is False
    assert state.invalid is True
    assert state.current_value == original


def test_placeholder_texts_are_defined_once_and_shared() -> None:
    from app.core.mastersheet import reader, values

    assert reader.PLACEHOLDER_TEXTS is values.PLACEHOLDER_TEXTS
    assert values.normalize_edit("yyyy/mm/dd", ValueType.TEXT).error_code == "PLACEHOLDER"


# --- reverting ----------------------------------------------------------------------

def test_editing_back_to_the_original_clears_dirty(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address, state = next((k, s) for k, s in document.cells.items() if s.value_type is ValueType.TEXT)
    original = state.original_value
    document.edit(address[0], address[1], "CHANGED")
    assert state.dirty
    before_count = len(document.dirty_cells)
    result = document.edit(address[0], address[1], original if original is not None else "")
    assert result.ok
    assert state.dirty is False
    assert len(document.dirty_cells) == before_count - 1


def test_revert_restores_the_original_and_clears_dirty(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address, state = next((k, s) for k, s in document.cells.items() if s.value_type is ValueType.TEXT)
    original = state.original_value
    document.edit(address[0], address[1], "CHANGED")
    document.revert(address[0], address[1])
    assert state.current_value == original
    assert state.dirty is False
    assert state not in document.dirty_cells


def test_dirty_count_follows_edits_and_reverts(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    targets = [k for k, s in document.cells.items() if s.value_type is ValueType.TEXT][:3]
    for row, column in targets:
        document.edit(row, column, "A")
    assert len(document.dirty_cells) == 3
    document.revert(*targets[0])
    assert len(document.dirty_cells) == 2
    assert document.is_dirty is True


# --- type-aware equality ------------------------------------------------------------

def test_same_date_compares_equal_regardless_of_time_of_construction() -> None:
    assert values_equal(dt.datetime(2026, 6, 3), dt.date(2026, 6, 3))


def test_number_one_is_not_equal_to_text_one() -> None:
    assert not values_equal(1, "1")


def test_number_one_equals_float_one() -> None:
    assert values_equal(1, 1.0)


def test_identifier_with_leading_zero_is_not_equal_to_its_number() -> None:
    assert not values_equal("0012", 12)


def test_blank_equals_only_blank() -> None:
    assert values_equal(None, None)
    assert not values_equal(None, "")


def test_dates_differing_by_a_day_are_not_equal() -> None:
    assert not values_equal(dt.datetime(2026, 6, 3), dt.datetime(2026, 6, 4))


# --- rejection rules ------------------------------------------------------------------

def test_template_row_edit_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    cell = _cell(document, 10, lambda c: c.column_key.endswith("|project name"))
    result = document.edit(10, cell.column, "X")
    assert not result.ok and result.error_code == D.ERR_ROW_NOT_EDITABLE


def test_example_row_edit_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    cell = _cell(document, 8, lambda c: c.column_key.endswith("|project name"))
    result = document.edit(8, cell.column, "X")
    assert not result.ok and result.error_code == D.ERR_ROW_NOT_EDITABLE


def test_comparison_row_edit_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    cell = _cell(document, 13, lambda c: c.column_key.endswith("|project name"))
    result = document.edit(13, cell.column, "X")
    assert not result.ok and result.error_code == D.ERR_ROW_NOT_EDITABLE


def test_implementation_row_edit_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    cell = _cell(document, 12, lambda c: c.column_key.endswith("|project name"))
    result = document.edit(12, cell.column, "X")
    assert not result.ok and result.error_code == D.ERR_ROW_NOT_EDITABLE


def test_formula_cell_edit_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    formula_cell = next(c for r in document.model.rows if r.row_type is RowType.DATA for c in r.cells if c.formula)
    result = document.edit(formula_cell.row, formula_cell.column, "X")
    assert not result.ok and result.error_code == D.ERR_FORMULA
    assert "read-only" in result.reason


def test_formula_cell_rejection_leaves_document_clean(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    formula_cell = next(c for r in document.model.rows if r.row_type is RowType.DATA for c in r.cells if c.formula)
    document.edit(formula_cell.row, formula_cell.column, "X")
    assert document.is_dirty is False


def test_hyperlink_cell_edit_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    link_cell = next(c for r in document.model.rows if r.row_type is RowType.DATA for c in r.cells if c.hyperlink)
    result = document.edit(link_cell.row, link_cell.column, "X")
    assert not result.ok and result.error_code == D.ERR_HYPERLINK


def test_unknown_generic_column_edit_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    generic = next(c for c in document.model.columns if not c.is_known)
    row = next(r for r in document.model.rows if r.row_type is RowType.DATA)
    cell = next((c for c in row.cells if c.column_key == generic.key), None)
    if cell is None:
        pytest.skip("no generic cell present in the first data row")
    result = document.edit(cell.row, cell.column, "X")
    assert not result.ok and result.error_code == D.ERR_GENERIC_COLUMN


def test_cell_outside_the_table_is_rejected(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    result = document.edit(9999, 1, "X")
    assert not result.ok and result.error_code == D.ERR_NOT_FOUND


def test_rejected_edit_returns_coordinate_reason_and_attempted_value(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    result = document.edit(10, 5, "ATTEMPT")
    assert result.coordinate == "E10"
    assert result.attempted == "ATTEMPT"
    assert result.reason


def test_invalid_date_text_is_rejected_and_marks_the_cell_invalid(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address = next(k for k, s in document.cells.items() if s.value_type is ValueType.DATE)
    result = document.edit(address[0], address[1], "2026-02-31")
    assert not result.ok and result.error_code == "INVALID_DATE"
    assert document.cells[address].invalid is True
    assert document.cells[address].dirty is False


def test_placeholder_text_is_rejected_for_a_date_cell(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address = next(k for k, s in document.cells.items() if s.value_type is ValueType.DATE)
    result = document.edit(address[0], address[1], "yyyy/mm/dd")
    assert not result.ok and result.error_code == "PLACEHOLDER"


def test_valid_date_text_is_accepted_as_a_real_date(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address = next(k for k, s in document.cells.items() if s.value_type is ValueType.DATE)
    result = document.edit(address[0], address[1], "2026-06-03")
    assert result.ok
    assert document.cells[address].current_value == dt.datetime(2026, 6, 3)


def test_clearing_a_text_cell_is_allowed_and_marks_dirty(tmp_path: Path) -> None:
    document = _document(SIX_SAY, tmp_path)
    address, state = next((k, s) for k, s in document.cells.items() if s.value_type is ValueType.TEXT and s.original_value)
    result = document.edit(address[0], address[1], "")
    assert result.ok
    assert state.current_value is None
    assert state.dirty is True


# --- read-only original file ----------------------------------------------------------

def test_editing_the_temporary_copy_never_touches_the_source(tmp_path: Path) -> None:
    source_before = _sha(SIX_SAY) if SIX_SAY.exists() else None
    document = _document(SIX_SAY, tmp_path)
    address = next(iter(document.cells))
    document.edit(address[0], address[1], "EDIT-ONLY-IN-MEMORY")
    if source_before is not None:
        assert _sha(SIX_SAY) == source_before
