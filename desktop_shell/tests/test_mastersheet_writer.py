"""Targeted MasterSheet cell patcher: validation-first, splice-only, byte-preserving."""

from __future__ import annotations

import datetime as dt

import pytest

from app.core.mastersheet.document import CellState, MasterSheetDocument
from app.core.mastersheet.models import ValueType
from app.core.mastersheet.writer import (
    ERR_BAD_VALUE,
    ERR_CELL_NOT_FOUND,
    ERR_NOT_DIRTY,
    ERR_STALE_STATE,
    _validate_cell,
    excel_serial,
    patch_worksheet,
    validate_change_set,
)

HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
SHEET = (
    HEADER
    + '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    + '<sheetData><row r="11">'
    + '<c r="B11" s="51"><v>1</v></c>'
    + '<c r="C11" s="52"><v>46176</v></c>'
    + '<c r="E11" s="51" t="s"><v>432</v></c>'
    + '<c r="O11" s="51" t="str"><f>IF(1&gt;0,"NG","OK")</f><v>OK</v></c>'
    + "</row></sheetData></worksheet>"
)


class _Doc:
    """Minimal stand-in exposing only what the writer reads, so the tests stay independent of the reader."""

    def __init__(self, states: dict[tuple[int, int], CellState], rejections: dict[tuple[int, int], tuple[str, str]] | None = None):
        self.cells = states
        self._rejections = rejections or {}

    @property
    def dirty_cells(self):
        return tuple(s for s in self.cells.values() if s.dirty)

    def _rejection(self, row: int, column: int):
        return self._rejections.get((row, column))


def _state(row: int, column: int, coordinate: str, vtype: ValueType, original, current, dirty=True, invalid=False, error=""):
    return CellState(
        address=(row, column),
        coordinate=coordinate,
        column_key="k",
        value_type=vtype,
        original_value=original,
        current_value=current,
        dirty=dirty,
        invalid=invalid,
        error=error,
    )


def _doc(*states, rejections=None) -> _Doc:
    return _Doc({s.address: s for s in states}, rejections)


def test_no_dirty_cells_returns_worksheet_unchanged():
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, 1, dirty=False))
    result = patch_worksheet(SHEET, doc)
    assert result.ok
    assert result.worksheet_xml == SHEET
    assert result.patched_coordinates == ()


def test_numeric_edit_replaces_only_the_target_cell_and_keeps_style():
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, 7))
    result = patch_worksheet(SHEET, doc)
    assert result.ok
    assert '<c r="B11" s="51"><v>7</v></c>' in result.worksheet_xml
    assert result.worksheet_xml.replace('<c r="B11" s="51"><v>7</v></c>', '<c r="B11" s="51"><v>1</v></c>') == SHEET


def test_unrelated_bytes_are_preserved_exactly():
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, 7))
    result = patch_worksheet(SHEET, doc)
    assert result.worksheet_xml.startswith(HEADER)
    assert '<c r="O11" s="51" t="str"><f>IF(1&gt;0,"NG","OK")</f><v>OK</v></c>' in result.worksheet_xml
    assert '<c r="E11" s="51" t="s"><v>432</v></c>' in result.worksheet_xml


def test_formula_cell_is_rejected_and_xml_is_not_touched():
    doc = _doc(
        _state(11, 15, "O11", ValueType.TEXT, "OK", "NG"),
        rejections={(11, 15): ("FORMULA_CELL", "Formula cells are read-only.")},
    )
    result = patch_worksheet(SHEET, doc)
    assert not result.ok
    assert result.issues[0].error_code == "FORMULA_CELL"
    assert result.worksheet_xml == ""


def test_all_or_nothing_one_bad_cell_blocks_the_whole_set():
    doc = _doc(
        _state(11, 2, "B11", ValueType.NUMBER, 1, 7),
        _state(11, 3, "C11", ValueType.DATE, 46176, "not-a-date"),
    )
    result = patch_worksheet(SHEET, doc)
    assert not result.ok
    assert [i.coordinate for i in result.issues] == ["C11"]
    assert result.worksheet_xml == ""


def test_nan_and_infinity_are_rejected():
    for bad in (float("nan"), float("inf")):
        doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, bad))
        _, issues = validate_change_set(doc)
        assert issues[0].error_code == ERR_BAD_VALUE


def test_bool_is_not_a_number():
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, True))
    _, issues = validate_change_set(doc)
    assert issues[0].error_code == ERR_BAD_VALUE


def test_invalid_state_is_reported_with_its_reason():
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, "x", invalid=True, error="Enter a number."))
    _, issues = validate_change_set(doc)
    assert issues[0].reason == "Enter a number."


def test_clean_state_passed_for_writing_is_rejected_as_not_dirty():
    clean = _state(11, 2, "B11", ValueType.NUMBER, 1, 1, dirty=False)
    doc = _doc(clean)
    issues = _validate_cell(doc, clean, False)
    assert issues[0].error_code == ERR_NOT_DIRTY


def test_state_not_owned_by_the_document_is_rejected_as_stale():
    owned = _state(11, 2, "B11", ValueType.NUMBER, 1, 7)
    foreign = _state(11, 2, "B11", ValueType.NUMBER, 1, 7)
    doc = _Doc({(11, 2): owned})
    issues = _validate_cell(doc, foreign, False)
    assert issues[0].error_code == ERR_STALE_STATE


def test_coordinate_mismatch_is_rejected_as_stale():
    doc = _doc(_state(11, 2, "C11", ValueType.NUMBER, 1, 7))
    _, issues = validate_change_set(doc)
    assert issues[0].error_code == ERR_STALE_STATE


def test_missing_cell_element_is_reported_not_created():
    doc = _doc(_state(11, 9, "I11", ValueType.TEXT, None, "x"))
    result = patch_worksheet(SHEET, doc)
    assert not result.ok
    assert result.issues[0].error_code == ERR_CELL_NOT_FOUND


def test_text_is_written_inline_and_escaped():
    doc = _doc(_state(11, 5, "E11", ValueType.TEXT, "old", "a & <b>"))
    result = patch_worksheet(SHEET, doc)
    assert result.ok
    assert 'r="E11" s="51" t="inlineStr"><is><t xml:space="preserve">a &amp; &lt;b&gt;</t></is></c>' in result.worksheet_xml


def test_clear_keeps_the_cell_element_and_style():
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, None))
    result = patch_worksheet(SHEET, doc)
    assert result.ok
    assert '<c r="B11" s="51"/>' in result.worksheet_xml


def test_date_serial_in_1900_system():
    assert excel_serial(dt.datetime(2026, 5, 1), date1904=False) == 46143


def test_date_serial_in_1904_system_differs_by_1462_days():
    value = dt.datetime(2026, 5, 1)
    assert excel_serial(value, date1904=True) == excel_serial(value, date1904=False) - 1462


def test_pre_1900_march_date_is_rejected():
    doc = _doc(_state(11, 3, "C11", ValueType.DATE, None, dt.datetime(1900, 1, 1)))
    _, issues = validate_change_set(doc, date1904=False)
    assert issues[0].error_code == ERR_BAD_VALUE


def test_date_is_written_as_serial_and_keeps_style():
    doc = _doc(_state(11, 3, "C11", ValueType.DATE, 46176, dt.datetime(2026, 5, 1)))
    result = patch_worksheet(SHEET, doc)
    assert result.ok
    assert '<c r="C11" s="52"><v>46143</v></c>' in result.worksheet_xml


def test_float_is_written_without_losing_precision():
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, 2.5))
    result = patch_worksheet(SHEET, doc)
    assert '<c r="B11" s="51"><v>2.5</v></c>' in result.worksheet_xml
