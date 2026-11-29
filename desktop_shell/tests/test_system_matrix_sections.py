"""Step 1: generic System Matrix sections, checked on all six samples and on synthetic layouts.

Sections are found from the code-bearing row (e.g. A00) with a descriptive name in the label block. The name is the
identifier; the code is metadata. Colour is not used. Expected counts are the values measured from the sample
workbooks in data/samples/SystemMatrix, not assumptions. Samples need ECU_INFO_SAMPLE_PASSWORD; the rest do not.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

import openpyxl
import pytest

from app.core.ecu_info.grid import SheetGrid
from app.core.system_matrix import parser

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "SystemMatrix"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")
requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample workbooks")

# Per sample, measured from the workbook: variant count, section count, first and last section (code, name).
EXPECTED = {
    "CR-GDI-HG27B-SY009-3.xlsx": (6, 84, ("A00", "ENGINE MODEL"), ("E00", "LINEAR AIR/FUEL RATIO SENSOR")),
    "CR-GDI-HG27B-SY009-4.xlsx": (6, 84, ("A00", "ENGINE MODEL"), ("E00", "LINEAR AIR/FUEL RATIO SENSOR")),
    "CR-GDI-HGMI01-SY004-2.xlsx": (17, 87, ("A00", "ENG MODEL"), ("F47", "FCAN GATEWAY UNIT")),
    "CR-GDI-HGMI01-SY006-0.xlsx": (10, 87, ("A00", "ENG MODEL"), ("F30", "HEAD LIGHT TYPE")),
    "CR-GDI-HGMI01-SY008-0.xlsx": (9, 87, ("A00", "ENG MODEL"), ("F30", "HEAD LIGHT TYPE")),
    "CR-PFI-HG28A-SY007-2.xlsx": (6, 75, ("A00", "PLANT"), ("A00", "YEAR CODE")),
}


def _grid_for(name: str) -> SheetGrid:
    from app.core.system_matrix import reader

    path = SAMPLES / name
    if not path.exists():
        pytest.skip(f"sample {name} is not present")
    package = reader._plain_package(path, (PASSWORD,))
    _, data = reader._select_embedded(package)
    workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    sheet = workbook[[n for n in workbook.sheetnames if parser.is_matrix_sheet(n)][0]]
    return SheetGrid.from_openpyxl(sheet)


def _grid(rows: list[list[object]]) -> SheetGrid:
    return SheetGrid(rows, 1, 1)


# --- per-sample completeness -------------------------------------------------------------------------

@requires_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_sample_variant_count_and_section_count(name: str) -> None:
    variants, sections_expected, _, _ = EXPECTED[name]
    grid = _grid_for(name)
    assert len(parser._find_variant_header(grid).columns) == variants
    assert len(parser.parse_sections(grid)) == sections_expected


@requires_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_sample_first_and_last_sections(name: str) -> None:
    _, _, first, last = EXPECTED[name]
    sections = parser.parse_sections(_grid_for(name))
    assert (sections[0].code, sections[0].name) == first
    assert (sections[-1].code, sections[-1].name) == last


@requires_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_section_has_a_name_code_and_options(name: str) -> None:
    sections = parser.parse_sections(_grid_for(name))
    assert all(section.name for section in sections)
    assert all(section.code and parser._CATEGORY_CODE.match(section.code) for section in sections)
    assert all(section.options for section in sections)


@requires_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_section_names_are_normalized_but_original_is_kept(name: str) -> None:
    sections = parser.parse_sections(_grid_for(name))
    for section in sections:
        assert section.normalized_name == parser.normalize(section.name)
        assert "  " not in section.name
        assert section.name == section.name.strip()


@requires_samples
def test_expected_engine_model_and_door_sections_in_sy009_3() -> None:
    names = [section.name for section in parser.parse_sections(_grid_for("CR-GDI-HG27B-SY009-3.xlsx"))]
    for expected in ("ENGINE MODEL", "DISPLACEMENT CLASS", "HEAD TYPE", "HANDLE", "DOOR TYPE", "TRANSMISSION"):
        assert expected in names


@requires_samples
def test_unknown_section_names_are_preserved_not_dropped() -> None:
    names = {section.name for section in parser.parse_sections(_grid_for("CR-PFI-HG28A-SY007-2.xlsx"))}
    assert "EMISSION SYSTEM" in names
    assert "ON BOARD DIAGNOSIS TYPE" in names


@requires_samples
def test_japanese_label_text_is_preserved_and_is_not_a_section() -> None:
    grid = _grid_for("CR-GDI-HG27B-SY009-3.xlsx")
    # F3 holds the Japanese label 量産部番 (mass production part number); it is metadata, not a section.
    assert grid.value(3, 6) == "量産部番"
    assert "量産部番" not in {section.name for section in parser.parse_sections(grid)}


# --- synthetic layouts (no sample files) -------------------------------------------------------------

def test_code_row_without_a_name_does_not_start_a_section() -> None:
    header = ["", "", "", "", "", "37820-5BF -A350-M6"]
    rows = [
        header,
        ["A00", "DOOR TYPE", "", "", "", None],
        ["", "4 DOOR", "1", "", "", "O"],
        ["", "5 DOOR", "2", "", "", None],
        ["N65", None, None, None, None, None],
        ["", "5 DOOR", "2", "", "", None],
    ]
    sections = parser.parse_sections(_grid(rows))
    assert len(sections) == 1
    assert sections[0].name == "DOOR TYPE"
    assert [option.label for option in sections[0].options] == ["4 DOOR", "5 DOOR", "5 DOOR"]


def test_unknown_section_name_is_kept_generically() -> None:
    header = ["", "", "", "", "", "37820-5BF -A350-M6"]
    rows = [header, ["Z99", "BRAND NEW SECTION NAME", "", "", "", None], ["", "Option X", "9", "", "", "O"]]
    sections = parser.parse_sections(_grid(rows))
    assert sections[0].code == "Z99"
    assert sections[0].name == "BRAND NEW SECTION NAME"
    assert sections[0].options[0].label == "Option X"
    assert sections[0].options[0].auxiliary_code == "9"


def test_section_name_whitespace_and_line_breaks_are_normalized() -> None:
    header = ["", "", "", "", "", "37820-5BF -A350-M6"]
    rows = [header, ["A00", "  DOOR\nTYPE  ", "", "", "", None], ["", "4 DOOR", "1", "", "", "O"]]
    section = parser.parse_sections(_grid(rows))[0]
    assert section.normalized_name == "door type"
    assert section.name == "DOOR\nTYPE"


def test_section_code_is_metadata_not_the_identifier() -> None:
    header = ["", "", "", "", "", "37820-5BF -A350-M6"]
    rows = [header, ["A00", "DOOR TYPE", "", "", "", None], ["", "4 DOOR", "1", "", "", "O"]]
    section = parser.parse_sections(_grid(rows))[0]
    assert section.code == "A00"
    assert section.normalized_name == "door type"
    assert "A00" not in section.normalized_name
