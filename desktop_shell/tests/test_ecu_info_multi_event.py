"""Regression tests for multiple ECU Info event blocks.

Parser cases use synthetic in-memory grids shaped like the ECU Info sheet: a section title row above each block,
a blank separator between blocks, and one event per block. They need no workbook and no password. Nothing from the
real workbooks is copied here.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from app.core.ecu_info.grid import SheetGrid
from app.core.ecu_info.parser import parse_factory_event
from app.core.ecu_info.query import events, filter_rows, flatten, part_numbers, to_tsv

_HEADER = ["Event", "MP No.", "ECU hard type", "Destination", "ECU label", "Part No.", "Calibration ID", "Diagnosis ID"]
_FIRST_SECTION = "Setting of ECU delivery to Honda Factory"
_SECOND_SECTION = "Setting of container HEX for reflash"


def _rows(*, second_section_hard_type: object = None, extra_events: tuple[str, ...] = ()) -> list[list[object]]:
    """Two sections with one event each; DAN Dummy has a second variant row, DAN Rewrite has one."""
    rows: list[list[object]] = [
        ["27.0MY", "MY", "62XS", "Project"],
        list(_HEADER),
        [_FIRST_SECTION, None, None, None, None, None, None, None],
        ["DAN Dummy", "MP1", "Mass Production", "KU", "ECU-A", "37820-A-1", "CAL-1", "DIAG-1"],
        ["", "MP1", "", "KU", "ECU-A", "37820-A-2", "CAL-2", "DIAG-2"],
        [None] * 8,
        [_SECOND_SECTION, None, None, None, None, None, None, None],
        ["DAN Rewrite", "MP1", second_section_hard_type, "KU", "ECU-B", "37820-B-1", "CAL-3", "DIAG-3"],
    ]
    for offset, name in enumerate(extra_events):
        rows.append([None] * 8)
        rows.append([f"Setting of section {offset + 3}"] + [None] * 7)
        rows.append([name, "MP1", "Mass Production", "KU", f"ECU-{offset + 3}", f"37820-X-{offset}", "CAL-X", "DIAG-X"])
    return rows


def _parse(rows: list[list[object]]):  # noqa: ANN202
    return parse_factory_event(SheetGrid(rows, 1, 1), source_name="synthetic.xlsx")


# --- parser: scan beyond the first block ---------------------------------------------

def test_parser_scans_past_the_blank_separator_into_the_second_block() -> None:
    sheet = _parse(_rows())
    assert [group.event for group in sheet.groups] == ["DAN Dummy", "DAN Rewrite"]


def test_each_event_keeps_its_section_title_separate_from_its_event_name() -> None:
    sheet = _parse(_rows())
    dummy, rewrite = sheet.groups
    assert dummy.section_name == _FIRST_SECTION
    assert rewrite.section_name == _SECOND_SECTION
    assert dummy.event == "DAN Dummy"
    assert rewrite.event == "DAN Rewrite"


def test_each_event_records_its_own_source_rows() -> None:
    sheet = _parse(_rows())
    dummy, rewrite = sheet.groups
    assert [v.excel_row for v in dummy.variants] == [4, 5]
    assert [v.excel_row for v in rewrite.variants] == [8]
    assert {v.excel_row for v in dummy.variants}.isdisjoint({v.excel_row for v in rewrite.variants})


def test_second_event_values_come_from_its_own_cells() -> None:
    rewrite = _parse(_rows()).groups[1]
    assert rewrite.variants[0].main.part_number == "37820-B-1"
    assert rewrite.variants[0].main.calibration_id == "CAL-3"
    assert rewrite.variants[0].main.diagnosis_id == "DIAG-3"
    assert rewrite.variants[0].container.ecu_label == "ECU-B"


def test_second_event_is_not_copied_from_the_first() -> None:
    dummy, rewrite = _parse(_rows()).groups
    assert rewrite.variants[0].main.part_number != dummy.variants[0].main.part_number
    assert rewrite.variants[0].main.calibration_id != dummy.variants[0].main.calibration_id


def test_missing_field_in_second_event_does_not_inherit_from_first() -> None:
    dummy, rewrite = _parse(_rows(second_section_hard_type=None)).groups
    dummy_hard = [a.value for a in dummy.attributes if a.label == "ECU hard type"]
    rewrite_hard = [a.value for a in rewrite.attributes if a.label == "ECU hard type"]
    assert dummy_hard == ["Mass Production"]
    assert rewrite_hard == []


def test_parser_accepts_an_unknown_future_event_name() -> None:
    sheet = _parse(_rows(extra_events=("DAN Future",)))
    assert [group.event for group in sheet.groups] == ["DAN Dummy", "DAN Rewrite", "DAN Future"]
    assert sheet.groups[2].section_name == "Setting of section 3"


def test_title_without_variant_rows_does_not_create_a_group() -> None:
    rows = _rows()
    rows.append([None] * 8)
    rows.append(["Setting of an empty section"] + [None] * 7)
    assert [group.event for group in _parse(rows).groups] == ["DAN Dummy", "DAN Rewrite"]


def test_populated_non_table_row_without_section_values_ends_the_scan() -> None:
    rows = _rows()
    rows.append([None] * 8)
    rows.append(["Tester output", "note", None, None, None, None, None, None])
    rows.append(["DAN Ghost", "MP9", "Mass Production", "KU", "ECU-Z", "37820-Z-1", "CAL-Z", "DIAG-Z"])
    assert [group.event for group in _parse(rows).groups] == ["DAN Dummy", "DAN Rewrite"]


def test_single_event_sheet_still_parses_as_one_group() -> None:
    rows = [
        ["27.0MY", "MY", "62XS", "Project"],
        list(_HEADER),
        ["DAN Dummy", "MP1", "Mass Production", "KU", "ECU-A", "37820-A-1", "CAL-1", "DIAG-1"],
        ["", "MP1", "", "KU", "ECU-A", "37820-A-2", "CAL-2", "DIAG-2"],
    ]
    sheet = _parse(rows)
    assert [group.event for group in sheet.groups] == ["DAN Dummy"]
    assert [v.excel_row for v in sheet.groups[0].variants] == [3, 4]
    assert sheet.groups[0].section_name == ""


# --- session, event filter and visible rows -----------------------------------------

@pytest.fixture
def session():  # noqa: ANN201
    from app.ecu_info.pages import EcuInfoSession

    s = EcuInfoSession()
    s.apply(_parse(_rows()))
    return s


def test_event_filter_lists_distinct_events_in_sheet_order() -> None:
    sheet = _parse(_rows())
    assert events(sheet) == ("DAN Dummy", "DAN Rewrite")


def test_event_filter_removes_duplicate_event_names() -> None:
    rows = _rows()
    rows.append([None] * 8)
    rows.append(["Setting of again"] + [None] * 7)
    rows.append(["DAN Dummy", "MP2", "Mass Production", "KU", "ECU-A", "37820-A-9", "CAL-9", "DIAG-9"])
    assert events(_parse(rows)) == ("DAN Dummy", "DAN Rewrite")


def test_selecting_one_event_shows_only_its_records(session) -> None:
    visible = filter_rows(session.rows, event="DAN Dummy", query="")
    assert {row.event for row in visible} == {"DAN Dummy"}
    assert len(visible) == 2


def test_selecting_the_second_event_shows_only_its_records(session) -> None:
    visible = filter_rows(session.rows, event="DAN Rewrite", query="")
    assert {row.event for row in visible} == {"DAN Rewrite"}
    assert [row.part_number for row in visible] == ["37820-B-1"]


def test_all_events_shows_records_from_both_events(session) -> None:
    visible = filter_rows(session.rows, event=None, query="")
    assert {row.event for row in visible} == {"DAN Dummy", "DAN Rewrite"}
    assert len(visible) == 3


def test_search_works_after_event_filtering(session) -> None:
    dummy_only = filter_rows(session.rows, event="DAN Dummy", query="CAL-2")
    assert [row.part_number for row in dummy_only] == ["37820-A-2"]
    assert filter_rows(session.rows, event="DAN Rewrite", query="CAL-2") == ()


def test_copy_part_numbers_uses_the_filtered_records(session) -> None:
    rewrite = filter_rows(session.rows, event="DAN Rewrite", query="")
    assert part_numbers(rewrite) == "37820-B-1"
    dummy = filter_rows(session.rows, event="DAN Dummy", query="")
    assert part_numbers(dummy) == "37820-A-1\n37820-A-2"


def test_copy_table_uses_the_filtered_records_and_their_source_rows(session) -> None:
    rewrite = filter_rows(session.rows, event="DAN Rewrite", query="")
    lines = to_tsv(rewrite).splitlines()
    assert len(lines) == 2  # header and one row
    assert lines[1].split("\t")[-1] == "8"


def test_each_flattened_row_keeps_its_event_association(session) -> None:
    by_event = {(row.event, row.excel_row) for row in flatten(session.sheet)}
    assert by_event == {("DAN Dummy", 4), ("DAN Dummy", 5), ("DAN Rewrite", 8)}


def test_identical_looking_variants_in_different_events_are_not_merged() -> None:
    rows = _rows()
    rows[7] = ["DAN Rewrite", "MP1", None, "KU", "ECU-A", "37820-A-1", "CAL-1", "DIAG-1"]
    session_rows = flatten(_parse(rows))
    identity = [(row.event, row.part_number, row.calibration_id, row.diagnosis_id) for row in session_rows]
    assert len(session_rows) == 3
    assert identity.count(("DAN Dummy", "37820-A-1", "CAL-1", "DIAG-1")) == 1
    assert identity.count(("DAN Rewrite", "37820-A-1", "CAL-1", "DIAG-1")) == 1
