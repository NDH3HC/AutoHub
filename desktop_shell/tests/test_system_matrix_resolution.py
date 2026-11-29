"""Step 2: per-variant semantic resolution of System Matrix sections.

Synthetic cases use the real `SectionOption` / `SystemMatrixSection` shapes. Sample cases read
the six CR workbooks and are skipped unless ECU_INFO_SAMPLE_PASSWORD is set.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

import openpyxl
import pytest

from app.core.system_matrix import parser as P
from app.core.system_matrix import reader
from app.core.system_matrix.models import SectionOption, SectionValue, SystemMatrixSection
from app.core.system_matrix.parser import resolve_section

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "data" / "samples" / "SystemMatrix"


def _door_type() -> SystemMatrixSection:
    # DOOR TYPE: "4 DOOR" (aux 1) marked in variants 0 and 2, "5 DOOR" (aux 2) marked in variant 1.
    return SystemMatrixSection(
        code="SY001-1",
        name="DOOR TYPE",
        normalized_name="DOOR TYPE",
        source_row=10,
        options=(
            SectionOption(
                label="4 DOOR",
                auxiliary_code="1",
                source_row=11,
                values_by_variant=("O", "", "O"),
            ),
            SectionOption(
                label="5 DOOR",
                auxiliary_code="2",
                source_row=12,
                values_by_variant=("", "O", ""),
            ),
        ),
    )


def test_single_confirmed_selection_is_the_selected_value_with_its_aux_code():
    section = _door_type()

    value = resolve_section(section, 1)

    assert isinstance(value, SectionValue)
    assert value.section_name == "DOOR TYPE"
    assert value.section_code == "SY001-1"
    assert value.selected_value == "5 DOOR"
    assert value.selected_values == ("5 DOOR",)
    assert value.auxiliary_code == "2"
    assert value.source_rows == (12,)


def test_multiple_confirmed_selections_are_all_kept_and_no_value_is_chosen():
    multi = SystemMatrixSection(
        code="SY001-1",
        name="DOOR TYPE",
        normalized_name="DOOR TYPE",
        source_row=10,
        options=(
            SectionOption(label="4 DOOR", auxiliary_code="1", source_row=11, values_by_variant=("O",)),
            SectionOption(label="5 DOOR", auxiliary_code="2", source_row=12, values_by_variant=("O",)),
        ),
    )

    resolved = resolve_section(multi, 0)

    assert resolved.selected_value is None
    assert resolved.selected_values == ("4 DOOR", "5 DOOR")
    assert resolved.auxiliary_code is None
    assert resolved.source_rows == (11, 12)


def test_no_confirmed_selection_gives_none_not_a_guess():
    unmarked = SystemMatrixSection(
        code="SY001-1",
        name="DOOR TYPE",
        normalized_name="DOOR TYPE",
        source_row=10,
        options=(
            SectionOption(label="4 DOOR", auxiliary_code="1", source_row=11, values_by_variant=("", "")),
            SectionOption(label="5 DOOR", auxiliary_code="2", source_row=12, values_by_variant=("", "")),
        ),
    )

    resolved = resolve_section(unmarked, 0)

    assert resolved.selected_value is None
    assert resolved.selected_values == ()
    assert resolved.auxiliary_code is None
    assert resolved.source_rows == ()


@pytest.mark.parametrize("raw", ["NY", "ABC", "12345-AB", "-", "x"])
def test_non_marker_values_are_never_treated_as_selections(raw):
    section = SystemMatrixSection(
        code="SY002-1",
        name="SOME SECTION",
        normalized_name="SOME SECTION",
        source_row=20,
        options=(SectionOption(label="OPT", auxiliary_code="1", source_row=21, values_by_variant=(raw,)),),
    )

    resolved = resolve_section(section, 0)

    assert resolved.selected_value is None
    assert resolved.selected_values == ()
    assert resolved.source_rows == ()


def test_resolution_does_not_change_the_raw_section_data():
    section = _door_type()
    before = section.options[0].values_by_variant

    resolve_section(section, 0)

    assert section.options[0].values_by_variant == before == ("O", "", "O")


# --- Sample-level checks -------------------------------------------------------------------------

_PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD")
_SAMPLE_FILES = sorted(SAMPLE_DIR.glob("CR-*.xlsx")) if SAMPLE_DIR.exists() else []
requires_password = pytest.mark.skipif(not _PASSWORD, reason="ECU_INFO_SAMPLE_PASSWORD not set")


def _sections_of(path: Path):
    package = reader._plain_package(path, (_PASSWORD,))
    _, data = reader._select_embedded(package)
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    sheet = wb[[n for n in wb.sheetnames if P.is_matrix_sheet(n)][0]]
    from app.core.ecu_info.grid import SheetGrid

    grid = SheetGrid.from_openpyxl(sheet)
    return P._find_variant_header(grid), P.parse_sections(grid)


_EXPECTED_SECTIONS = {
    "SY009-3": (84, 257, 6),
    "SY009-4": (84, 317, 6),
    "SY004-2": (87, 329, 17),
    "SY006-0": (87, 324, 10),
    "SY008-0": (87, 319, 9),
    "SY007-2": (75, 178, 6),
}


@requires_password
@pytest.mark.parametrize("path", _SAMPLE_FILES, ids=lambda p: p.name[:20])
def test_reader_populates_sections_with_the_measured_counts(path: Path):
    workbook = reader.read_system_matrix(path, (_PASSWORD,), path.name)

    expected = next(v for k, v in _EXPECTED_SECTIONS.items() if k in path.name)
    sections, options, variants = expected
    assert len(workbook.sections) == sections
    assert sum(len(s.options) for s in workbook.sections) == options
    assert len(workbook.variants) == variants


@requires_password
@pytest.mark.parametrize("path", _SAMPLE_FILES, ids=lambda p: p.name[:20])
def test_sample_resolution_is_consistent_with_raw_markers(path: Path):
    layout, sections = _sections_of(path)

    assert sections
    for section in sections:
        for vi in range(len(layout.columns)):
            value = resolve_section(section, vi)
            raw_selected = [o for o in section.options if o.values_by_variant[vi] == "O"]
            assert value.selected_values == tuple(o.label for o in raw_selected)
            if len(raw_selected) == 1:
                assert value.selected_value == raw_selected[0].label
                assert value.auxiliary_code == raw_selected[0].auxiliary_code
            else:
                assert value.selected_value is None
                assert value.auxiliary_code is None
