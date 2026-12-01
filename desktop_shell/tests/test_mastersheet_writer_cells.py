"""MasterSheet writer: attribute preservation, source-type gate, shared strings, date system."""

from __future__ import annotations

import datetime as dt

import pytest

from app.core.excel.ooxml_dates import read_date1904
from app.core.excel.ooxml_package import OoxmlPackageError
from app.core.mastersheet.models import ValueType
from app.core.mastersheet.shared_strings import SharedStringsError, SharedStringTable
from app.core.mastersheet.writer import ERR_UNSUPPORTED_SOURCE, patch_worksheet
from tests.test_mastersheet_writer import _doc, _state

HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
SST = (
    HEADER
    + '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="3" uniqueCount="2">'
    + "<si><t>alpha</t></si>"
    + '<si><r><t>rich</t></r><r><t xml:space="preserve"> text</t></r></si>'
    + "</sst>"
)


def _sheet(cells: str) -> str:
    return (
        HEADER
        + '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + f"<sheetData><row r=\"11\">{cells}</row></sheetData></worksheet>"
    )


# --- attribute preservation -------------------------------------------------

def test_unknown_attributes_survive_a_text_rewrite_and_only_t_changes():
    xml = _sheet('<c r="B11" s="51" cm="1" ph="1" t="s"><v>0</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.TEXT, "alpha", "beta"))
    result = patch_worksheet(xml, doc, shared_strings_xml=SST)
    assert result.ok
    assert '<c r="B11" s="51" cm="1" ph="1" t="s"><v>2</v></c>' in result.worksheet_xml


def test_number_rewrite_drops_t_but_keeps_other_attributes():
    xml = _sheet('<c r="B11" s="51" cm="1" t="n"><v>1</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, 5))
    result = patch_worksheet(xml, doc)
    assert result.ok
    assert '<c r="B11" s="51" cm="1"><v>5</v></c>' in result.worksheet_xml


def test_cleared_cell_keeps_attributes_and_self_closes():
    xml = _sheet('<c r="B11" s="51" vm="3"><v>1</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 1, None))
    result = patch_worksheet(xml, doc)
    assert result.ok
    assert '<c r="B11" s="51" vm="3"/>' in result.worksheet_xml


@pytest.mark.parametrize("source_type", ["b", "e", "str"])
def test_source_cells_with_unsupported_types_are_refused(source_type):
    xml = _sheet(f'<c r="B11" s="51" t="{source_type}"><v>0</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.NUMBER, 0, 1))
    result = patch_worksheet(xml, doc)
    assert not result.ok
    assert [issue.error_code for issue in result.issues] == [ERR_UNSUPPORTED_SOURCE]


def test_refusal_leaves_no_partial_output():
    xml = _sheet('<c r="B11" s="51"><v>1</v></c><c r="C11" s="51" t="b"><v>1</v></c>')
    doc = _doc(
        _state(11, 2, "B11", ValueType.NUMBER, 1, 2),
        _state(11, 3, "C11", ValueType.NUMBER, 1, 2),
    )
    result = patch_worksheet(xml, doc)
    assert not result.ok
    assert result.worksheet_xml == ""


def test_date_value_uses_the_supplied_date_system():
    xml = _sheet('<c r="C11" s="52"><v>46176</v></c>')
    value = dt.datetime(2026, 5, 2)
    doc = _doc(_state(11, 3, "C11", ValueType.DATE, dt.datetime(2026, 5, 1), value))
    result_1900 = patch_worksheet(xml, doc, date1904=False)
    result_1904 = patch_worksheet(xml, doc, date1904=True)
    # 2026-05-02: 1900 system serial 46144; 1904 system serial is 1462 days lower.
    assert "<v>46144</v>" in result_1900.worksheet_xml
    assert "<v>44682</v>" in result_1904.worksheet_xml


# --- shared strings -----------------------------------------------------------

def test_existing_plain_text_is_reused_without_appending():
    table = SharedStringTable(SST)
    edit = table.with_changes(["alpha"], 0)
    assert edit.indexes == (0,)
    assert edit.appended == 0
    assert edit.xml == SST


def test_new_text_is_appended_and_counts_are_updated():
    edit = SharedStringTable(SST).with_changes(["gamma"], 1)
    assert edit.indexes == (2,)
    assert edit.appended == 1
    assert 'uniqueCount="3"' in edit.xml
    assert 'count="4"' in edit.xml
    assert edit.xml.index("<si><t xml:space=\"preserve\">gamma</t></si>") < edit.xml.index("</sst>")


def test_rich_text_entries_are_left_byte_identical():
    edit = SharedStringTable(SST).with_changes(["delta"], 0)
    rich = '<si><r><t>rich</t></r><r><t xml:space="preserve"> text</t></r></si>'
    assert rich in edit.xml


def test_text_is_escaped_and_unicode_is_kept():
    edit = SharedStringTable(SST).with_changes(["a & <b> 東京"], 0)
    assert "a &amp; &lt;b&gt; 東京" in edit.xml


def test_leading_zeros_are_stored_as_text():
    edit = SharedStringTable(SST).with_changes(["00123"], 0)
    assert '<t xml:space="preserve">00123</t>' in edit.xml


def test_text_edit_uses_shared_string_reference_in_worksheet():
    xml = _sheet('<c r="B11" s="51"><v>1</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.TEXT, None, "gamma"))
    result = patch_worksheet(xml, doc, shared_strings_xml=SST)
    assert result.ok
    assert '<c r="B11" s="51" t="s"><v>2</v></c>' in result.worksheet_xml
    assert result.shared_strings_xml is not None
    assert result.shared_string_count_delta == 1


def test_missing_shared_strings_part_falls_back_to_inline_text():
    xml = _sheet('<c r="B11" s="51"><v>1</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.TEXT, None, "a & b"))
    result = patch_worksheet(xml, doc, shared_strings_xml=None)
    assert result.ok
    assert '<c r="B11" s="51" t="inlineStr"><is><t xml:space="preserve">a &amp; b</t></is></c>' in result.worksheet_xml
    assert result.shared_strings_xml is None


def test_replacing_a_shared_string_cell_decrements_the_count():
    xml = _sheet('<c r="B11" s="51" t="s"><v>0</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.TEXT, "alpha", "beta"))
    result = patch_worksheet(xml, doc, shared_strings_xml=SST)
    assert result.ok
    assert result.shared_string_count_delta == 0


def test_control_characters_are_refused_before_any_change():
    xml = _sheet('<c r="B11" s="51"><v>1</v></c>')
    doc = _doc(_state(11, 2, "B11", ValueType.TEXT, None, "bad\x01text"))
    result = patch_worksheet(xml, doc, shared_strings_xml=SST)
    assert not result.ok
    assert result.worksheet_xml == ""


def test_malformed_shared_strings_raise_a_typed_error():
    with pytest.raises(SharedStringsError):
        SharedStringTable('<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="1" uniqueCount="9"></sst>')


# --- date system ----------------------------------------------------------------

def _workbook(pr: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<workbookPr{pr}/></workbook>"
    ).encode("utf-8")


@pytest.mark.parametrize(
    ("pr", "expected"),
    [
        ("", False),
        (' date1904="0"', False),
        (' date1904="false"', False),
        (' date1904="1"', True),
        (' date1904="true"', True),
    ],
)
def test_read_date1904_accepts_documented_values(pr, expected):
    assert read_date1904(_workbook(pr)) is expected


def test_read_date1904_rejects_unknown_values():
    with pytest.raises(OoxmlPackageError) as info:
        read_date1904(_workbook(' date1904="yes"'))
    assert info.value.code == "INVALID_DATE_SYSTEM"
