"""Regression tests: only ECU variant records with a valid MP are returned.

Synthetic in-memory grids shaped like the ECU Info sheet. No workbook or password is needed. Expected values are
the synthetic cell values written here, not data copied from the real workbooks.
"""

from __future__ import annotations

import pytest

from app.core.ecu_info.grid import SheetGrid
from app.core.ecu_info.parser import is_valid_mp, normalize_display_text, parse_factory_event
from app.core.ecu_info.query import events, filter_rows, flatten, part_numbers, to_tsv

_HEADER = ["Event", "MP No.", "ECU hard type", "Destination", "ECU label", "Part No.", "Calibration ID", "Diagnosis ID"]
_TITLE_DUMMY = "Setting of ECU delivery to Honda Factory"
_TITLE_REWRITE = "Setting of container HEX for reflash"


def _sheet(*body: list[object]):  # noqa: ANN202
    rows: list[list[object]] = [["27.0MY", "MY", "62XS", "Project"], list(_HEADER)]
    rows.extend(list(r) for r in body)
    return parse_factory_event(SheetGrid(rows, 1, 1), source_name="synthetic.xlsx")


def _row(event: object, mp: object, *, hard: object = "Mass Production", part: str = "37820-X-1") -> list[object]:
    return [event, mp, hard, "KU", "ECU-X", part, "CAL-X", "DIAG-X"]


def _title(text: str) -> list[object]:
    return [text] + [None] * 7


def _standard_body() -> list[list[object]]:
    return [
        _title(_TITLE_DUMMY),
        _row("DAN Dummy", "MP1", part="37820-A-1"),
        _row(None, "MP1", part="37820-A-2"),
        [None] * 8,
        _title(_TITLE_REWRITE),
        _row("DAN Rewrite", "MP1", hard="Inactive", part="37820-B-1"),
    ]


# 1. Event newline normalisation ----------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("DAN\nDummy", "DAN Dummy"),
        ("DAN\r\nRewrite", "DAN Rewrite"),
        ("DAN\tDummy", "DAN Dummy"),
        ("DAN   \n   Dummy  ", "DAN Dummy"),
        ("  DAN Dummy  ", "DAN Dummy"),
        ("DAN-Dummy", "DAN-Dummy"),
    ],
)
def test_display_text_collapses_line_breaks_and_whitespace(raw: str, expected: str) -> None:
    assert normalize_display_text(raw) == expected


def test_event_newlines_are_normalised_in_the_parsed_model() -> None:
    sheet = _sheet(_title(_TITLE_DUMMY), _row("DAN\nDummy", "MP1"), _title(_TITLE_REWRITE), _row("DAN\r\nRewrite", "MP1"))
    assert [group.event for group in sheet.groups] == ["DAN Dummy", "DAN Rewrite"]


# 2. Valid MP retained --------------------------------------------------------------

@pytest.mark.parametrize("mp", ["MP1", "MP2", "MP4", "MP6", "MPx", "MP12"])
def test_valid_mp_is_accepted(mp: str) -> None:
    assert is_valid_mp(mp)


def test_valid_mp_variant_is_retained() -> None:
    sheet = _sheet(_title(_TITLE_DUMMY), _row("DAN Dummy", "MP4", part="37820-A-1"))
    assert [v.main.part_number for v in sheet.groups[0].variants] == ["37820-A-1"]


# 3. Invalid MP skipped -------------------------------------------------------------

@pytest.mark.parametrize("mp", [None, "", "   ", "---", "Main", "Boot", "Example", "Calibration label", "XX1", "MP"])
def test_invalid_mp_is_not_accepted(mp: object) -> None:
    assert not is_valid_mp(mp)


@pytest.mark.parametrize("mp", ["---", "Main", "Boot", None, ""])
def test_row_with_invalid_mp_is_skipped(mp: object) -> None:
    sheet = _sheet(_title(_TITLE_DUMMY), _row("DAN Dummy", "MP1", part="37820-A-1"), _row(None, mp, part="37820-BAD"))
    assert [v.main.part_number for v in sheet.groups[0].variants] == ["37820-A-1"]


# 4. Section heading never becomes an Event -------------------------------------------

def test_section_heading_is_never_an_event() -> None:
    sheet = _sheet(*_standard_body())
    assert _TITLE_REWRITE not in [group.event for group in sheet.groups]
    assert _TITLE_DUMMY not in [group.event for group in sheet.groups]


def test_section_heading_is_kept_as_section_name_only() -> None:
    sheet = _sheet(*_standard_body())
    assert [group.section_name for group in sheet.groups] == [_TITLE_DUMMY, _TITLE_REWRITE]


# 5. Section heading does not populate ECU settings -------------------------------------

def test_section_heading_does_not_populate_any_ecu_setting() -> None:
    sheet = _sheet(*_standard_body())
    values = [attribute.value for group in sheet.groups for attribute in group.attributes]
    assert _TITLE_REWRITE not in values
    assert _TITLE_DUMMY not in values


def test_section_heading_is_not_a_fallback_for_a_blank_setting() -> None:
    body = _standard_body()
    body[5] = _row("DAN Rewrite", "MP1", hard=None, part="37820-B-1")
    sheet = _sheet(*body)
    rewrite = sheet.groups[1]
    assert [a.label for a in rewrite.attributes if a.label == "ECU hard type"] == []
    assert _TITLE_REWRITE not in [a.value for a in rewrite.attributes]


# 6. Instruction / calibration rows without a valid MP are skipped ---------------------------

@pytest.mark.parametrize(
    "text",
    ["Calibration for ECU rewriting", "ECU ID for rewriting the software", "$F110", "$F181", "$2600", "22"],
)
def test_instruction_rows_without_valid_mp_are_skipped(text: str) -> None:
    sheet = _sheet(
        _title(_TITLE_DUMMY),
        _row("DAN Dummy", "MP1", part="37820-A-1"),
        [text, "---", "---", "---", "---", "---", "---", "---"],
    )
    parts = [v.main.part_number for g in sheet.groups for v in g.variants]
    assert parts == ["37820-A-1"]


# 7 and 8. Valid DAN Dummy and DAN Rewrite rows retained -------------------------------

def test_valid_dan_dummy_rows_are_retained() -> None:
    dummy = _sheet(*_standard_body()).groups[0]
    assert dummy.event == "DAN Dummy"
    assert [v.main.part_number for v in dummy.variants] == ["37820-A-1", "37820-A-2"]


def test_valid_dan_rewrite_rows_are_retained() -> None:
    rewrite = _sheet(*_standard_body()).groups[1]
    assert rewrite.event == "DAN Rewrite"
    assert [v.main.part_number for v in rewrite.variants] == ["37820-B-1"]


# 9. Event filter has no section entry ------------------------------------------------

def test_event_filter_contains_only_real_events() -> None:
    assert events(_sheet(*_standard_body())) == ("DAN Dummy", "DAN Rewrite")


def test_event_filter_has_no_section_heading_or_invalid_row_event() -> None:
    body = _standard_body() + [[None] * 8, _row("Stray Event", "---", part="37820-BAD")]
    assert events(_sheet(*body)) == ("DAN Dummy", "DAN Rewrite")


# 10. Counts include valid variants only ----------------------------------------------

def test_variant_count_excludes_rows_without_valid_mp() -> None:
    body = _standard_body() + [_row("DAN Rewrite", "---", part="37820-BAD"), _row("DAN Rewrite", "Main", part="37820-BAD2")]
    sheet = _sheet(*body)
    assert sheet.variant_count == 3
    assert len(flatten(sheet)) == 3


# 11. Search and copy exclude skipped rows ---------------------------------------------

def test_search_never_finds_a_skipped_row() -> None:
    body = _standard_body() + [_row("DAN Rewrite", "---", part="37820-BAD")]
    rows = flatten(_sheet(*body))
    assert filter_rows(rows, event=None, query="37820-BAD") == ()
    assert [row.part_number for row in filter_rows(rows, event=None, query="37820-B-1")] == ["37820-B-1"]


def test_copied_part_numbers_exclude_skipped_rows() -> None:
    body = _standard_body() + [_row("DAN Rewrite", "---", part="37820-BAD")]
    rows = flatten(_sheet(*body))
    numbers = part_numbers(rows).splitlines()
    assert "37820-BAD" not in numbers
    assert numbers == ["37820-A-1", "37820-A-2", "37820-B-1"]


def test_copied_table_excludes_skipped_rows() -> None:
    body = _standard_body() + [_row("DAN Rewrite", "---", part="37820-BAD")]
    text = to_tsv(flatten(_sheet(*body)))
    assert "37820-BAD" not in text
    assert "Setting of" not in text
    assert len(text.splitlines()) == 1 + 3


# Negative: a sheet with no valid variant at all is an error, not an empty success ----

def test_sheet_with_no_valid_mp_raises() -> None:
    from app.core.ecu_info.errors import EcuInfoError

    with pytest.raises(EcuInfoError):
        _sheet(_title(_TITLE_DUMMY), _row("DAN Dummy", "---", part="37820-BAD"))
