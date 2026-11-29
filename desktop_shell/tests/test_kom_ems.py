"""KoM EMS components: both confirmed layouts, partial rows, unknown columns, identifiers, S/B rules, provenance.

Synthetic tables only. Sample-backed counts are checked when the sample folder exists.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.kom.ems_components import is_ems_table, normalize_ems
from app.core.pptx.pptx_handler import PptxHandler

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "KoM"
_SAMPLE_62XS = "62XS Development Requirement Document for Kick Off Meeting Rev08_.pptx"
_SAMPLE_6SAAMMC = "6SAAMMC Development Requirement Document for Kick Off Meeting 20250127\u3000Toss.pptx"

SUPPLIER_LAYOUT = [
    ["No.", "Component", "Supplier", "Remarks"],
    ["1", "ECU", "Bosch", "MG1 CS022"],
    ["2", "Lambda sensor", "Bosch", ""],
    ["3", "Injector", "", "Hi-Z"],
]
PART_LAYOUT = [
    ["#", "Part Name", "Part No.", "Type"],
    ["1", "ELECTRONIC CONTROL UNIT", "37820-6SAA-****-M6", ""],
    ["2", "Intake sensor", "00123-AB-0045", ""],
]
UNKNOWN_COLUMN = [
    ["No.", "Component", "Supplier", "Qualification", "Remarks"],
    ["1", "ECU", "Bosch", "PPAP-7", "note"],
]
REASON_TABLE = [
    ["", "62XS", "", "6WZZ", "6WZX", "Reason"],
    ["", "AP2", "", "AP2", "AP2", "changed"],
]


def _deck(tmp_path: Path, rows: list[list[str]]) -> Path:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(0.5), Inches(1), Inches(8), Inches(3))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            shape.table.cell(r, c).text = text
    path = tmp_path / "ems.pptx"
    prs.save(str(path))
    return path


def _table(tmp_path: Path, rows: list[list[str]]):
    with PptxHandler.open(_deck(tmp_path, rows)) as handler:
        return handler.get_slide_elements_detailed(1).tables[0]


# --- detection ------------------------------------------------------------------------

def test_supplier_layout_is_detected_as_ems(tmp_path: Path) -> None:
    assert is_ems_table(_table(tmp_path, SUPPLIER_LAYOUT))


def test_part_list_layout_is_detected_as_ems(tmp_path: Path) -> None:
    assert is_ems_table(_table(tmp_path, PART_LAYOUT))


def test_variant_reason_table_is_not_ems(tmp_path: Path) -> None:
    assert not is_ems_table(_table(tmp_path, REASON_TABLE))


# --- layouts --------------------------------------------------------------------------

def test_supplier_layout_normalizes_to_component_supplier_fields(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, SUPPLIER_LAYOUT))
    assert result.layout == "COMPONENT_SUPPLIER"
    first = result.components[0]
    assert (first.sequence_number, first.component_name, first.supplier, first.remarks) == ("1", "ECU", "Bosch", "MG1 CS022")
    assert first.part_number is None


def test_part_list_layout_normalizes_to_part_fields(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, PART_LAYOUT))
    assert result.layout == "PART_LIST"
    first = result.components[0]
    assert first.part_name == "ELECTRONIC CONTROL UNIT"
    assert first.part_number == "37820-6SAA-****-M6"
    assert first.part_type is None


# --- partial rows and unknown columns --------------------------------------------------

def test_partially_populated_rows_are_kept_with_missing_values_as_none(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, SUPPLIER_LAYOUT))
    assert len(result.components) == 3
    injector = result.components[2]
    assert injector.supplier is None
    assert injector.remarks == "Hi-Z"


def test_unknown_column_is_kept_in_additional_fields_not_dropped(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, UNKNOWN_COLUMN))
    extra = dict(result.components[0].additional_fields)
    assert extra == {"Qualification": "PPAP-7"}


# --- identifiers ----------------------------------------------------------------------

def test_identifiers_keep_leading_zeros_letters_hyphens_and_asterisks(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, PART_LAYOUT))
    assert result.components[0].part_number == "37820-6SAA-****-M6"
    assert result.components[1].part_number == "00123-AB-0045"
    assert result.components[1].part_number.startswith("00123")


def test_identifiers_are_strings_never_converted(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, PART_LAYOUT))
    assert isinstance(result.components[1].part_number, str)


# --- S and B number rules -----------------------------------------------------------

def test_header_map_has_no_s_or_b_number_target_at_all() -> None:
    # The mapping is the rule: no header text may ever route to an S or B number field.
    from app.core.kom.ems_components import _HEADER_MAP

    targets = set(_HEADER_MAP.values())
    assert "s_number" not in targets
    assert "b_number" not in targets


def test_no_s_or_b_number_field_is_populated_for_either_layout(tmp_path: Path) -> None:
    for rows in (SUPPLIER_LAYOUT, PART_LAYOUT):
        result = normalize_ems(_table(tmp_path, rows))
        assert "s_number" not in result.present_fields
        assert "b_number" not in result.present_fields


def test_part_number_is_not_mapped_to_s_or_b_number(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, PART_LAYOUT))
    assert result.present_fields.count("part_number") == 1
    assert all(name not in result.present_fields for name in ("s_number", "b_number"))


# --- provenance -----------------------------------------------------------------------

def test_component_keeps_slide_shape_row_and_source_cells(tmp_path: Path) -> None:
    result = normalize_ems(_table(tmp_path, SUPPLIER_LAYOUT))
    component = result.components[1]
    assert component.slide_number == 1
    assert component.source_shape
    assert component.source_row == 2
    assert (2, 0) in component.source_cells
    assert component.raw_row == ("2", "Lambda sensor", "Bosch", "")


# --- sample-backed --------------------------------------------------------------------

requires_samples = pytest.mark.skipif(
    not SAMPLES.is_dir(), reason=f"sample folder not available at the configured path: {SAMPLES}"
)


@requires_samples
def test_62xs_sample_ems_has_supplier_layout_with_13_components() -> None:
    path = SAMPLES / _SAMPLE_62XS
    if not path.exists():
        pytest.skip("62XS sample not present")
    with PptxHandler.open(path) as handler:
        table = handler.get_slide_elements_detailed(54).tables[0]
    result = normalize_ems(table)
    assert result.layout == "COMPONENT_SUPPLIER"
    assert len(result.components) == 13
    assert "s_number" not in result.present_fields


@requires_samples
def test_6saammc_sample_ems_has_part_list_layout_with_5_components() -> None:
    path = SAMPLES / _SAMPLE_6SAAMMC
    if not path.exists():
        pytest.skip("6SAAMMC sample not present")
    with PptxHandler.open(path) as handler:
        table = handler.get_slide_elements_detailed(43).tables[0]
    result = normalize_ems(table)
    assert result.layout == "PART_LIST"
    assert len(result.components) == 5
    assert all(c.part_type is None for c in result.components)
