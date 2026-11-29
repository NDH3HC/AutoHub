"""KoM Basic specification normalization: variant matrix, label/value blocks, units, blanks, merges, provenance.

Synthetic decks only in the committed tests. The 62XS sample check runs only when the sample folder exists.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.kom.basic_fields import (
    normalize_key,
    normalize_label_value,
    normalize_variant_matrix,
    split_unit,
)
from app.core.pptx.pptx_handler import PptxHandler

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "KoM"
_SAMPLE_62XS = "62XS Development Requirement Document for Kick Off Meeting Rev08_.pptx"

MATRIX_ROWS = [
    ["", "62XW", "62XS"],
    ["Engine type", "1.5L L4 GDI", "1.5L L4 GDI"],
    ["Transmission", "CVT", ""],
    ["Maximum Power（kW/rpm）", "66/6000", "66/6000"],
    ["Unknown spec", "A-1", "A-2"],
]
POWER_TORQUE_ROWS = [
    ["Power", "66 kW/6000rpm"],
    ["Torque", "108 Nm/4800rpm"],
    ["Note", "Reference only"],
]


def _deck(tmp_path: Path, rows: list[list[str]], merge_pairs: list[tuple[int, int, int, int]] = ()) -> Path:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(0.5), Inches(1), Inches(8), Inches(3))
    table = shape.table
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    for r0, c0, r1, c1 in merge_pairs:
        table.cell(r0, c0).merge(table.cell(r1, c1))
    path = tmp_path / "basic.pptx"
    presentation.save(str(path))
    return path


def _table(path: Path):
    with PptxHandler.open(path) as handler:
        return handler.get_slide_elements_detailed(1).tables[0]


# --- keys and units -------------------------------------------------------------------

def test_normalize_key_folds_width_and_whitespace_but_keeps_source_name_separately() -> None:
    assert normalize_key("Bore ｘ  Stroke") == "bore x stroke"


def test_explicit_parenthesised_unit_is_split_from_label() -> None:
    assert split_unit("Maximum Power（kW/rpm）") == ("Maximum Power", "kW/rpm")
    assert split_unit("Displacement（cc）") == ("Displacement", "cc")


def test_plain_word_in_parentheses_is_not_taken_as_unit() -> None:
    assert split_unit("Option (Optional)") == ("Option (Optional)", None)


def test_label_without_suffix_has_no_unit() -> None:
    assert split_unit("Engine type") == ("Engine type", None)


# --- variant matrix -------------------------------------------------------------------

def test_variant_keys_come_from_header_row_and_keep_display_names(tmp_path: Path) -> None:
    result = normalize_variant_matrix(_table(_deck(tmp_path, MATRIX_ROWS)))
    assert result.variant_keys == ("62XW", "62XS")


def test_fields_carry_values_by_variant_and_keep_unknown_names(tmp_path: Path) -> None:
    result = normalize_variant_matrix(_table(_deck(tmp_path, MATRIX_ROWS)))
    names = [f.normalized_name for f in result.fields]
    assert "unknown spec" in names
    engine = next(f for f in result.fields if f.normalized_name == "engine type")
    assert engine.values_by_variant == {"62XW": "1.5L L4 GDI", "62XS": "1.5L L4 GDI"}


def test_blank_value_is_missing_none_not_empty_string(tmp_path: Path) -> None:
    result = normalize_variant_matrix(_table(_deck(tmp_path, MATRIX_ROWS)))
    transmission = next(f for f in result.fields if f.normalized_name == "transmission")
    assert transmission.values_by_variant == {"62XW": "CVT", "62XS": None}


def test_unit_from_label_is_recorded_with_its_source_and_value_is_unchanged(tmp_path: Path) -> None:
    result = normalize_variant_matrix(_table(_deck(tmp_path, MATRIX_ROWS)))
    power = next(f for f in result.fields if f.normalized_name == "maximum power")
    assert power.unit == "kW/rpm"
    assert power.unit_source == "label"
    assert power.values_by_variant["62XS"] == "66/6000"


def test_source_cells_and_slide_provenance_are_kept(tmp_path: Path) -> None:
    result = normalize_variant_matrix(_table(_deck(tmp_path, MATRIX_ROWS)))
    engine = next(f for f in result.fields if f.normalized_name == "engine type")
    assert engine.source_slide == 1
    assert engine.source_shape
    coords = [(c.row, c.column) for c in engine.source_cells]
    assert coords == [(1, 0), (1, 1), (1, 2)]
    assert engine.raw_values == ("1.5L L4 GDI", "1.5L L4 GDI")


def test_merged_value_cell_keeps_its_merge_origin(tmp_path: Path) -> None:
    rows = [["", "62XW", "62XS"], ["Engine type", "1.5L L4 GDI", ""], ["Transmission", "CVT", "CVT"]]
    path = _deck(tmp_path, rows, merge_pairs=[(1, 1, 1, 2)])
    result = normalize_variant_matrix(_table(path))
    engine = next(f for f in result.fields if f.normalized_name == "engine type")
    assert engine.values_by_variant["62XW"] == "1.5L L4 GDI"
    assert engine.values_by_variant["62XS"] == "1.5L L4 GDI"
    assert "62XS" in engine.merged_variants
    assert "62XW" not in engine.merged_variants


# --- label/value ----------------------------------------------------------------------

def test_vertical_power_torque_pairs_are_normalized_with_units_when_explicit(tmp_path: Path) -> None:
    result = normalize_label_value(_table(_deck(tmp_path, POWER_TORQUE_ROWS)))
    labels = {p.normalized_label: p for p in result.label_values}
    assert labels["power"].value == "66 kW/6000rpm"
    assert labels["torque"].value == "108 Nm/4800rpm"
    assert labels["power"].unit is None


def test_unknown_label_value_pair_is_preserved_generically(tmp_path: Path) -> None:
    result = normalize_label_value(_table(_deck(tmp_path, POWER_TORQUE_ROWS)))
    note = next(p for p in result.label_values if p.normalized_label == "note")
    assert note.value == "Reference only"
    assert note.raw_text == "Note | Reference only"


def test_label_value_keeps_source_cells(tmp_path: Path) -> None:
    result = normalize_label_value(_table(_deck(tmp_path, POWER_TORQUE_ROWS)))
    power = next(p for p in result.label_values if p.normalized_label == "power")
    assert [(c.row, c.column) for c in power.source_cells] == [(0, 0), (0, 1)]


# --- sample-backed --------------------------------------------------------------------

requires_samples = pytest.mark.skipif(
    not SAMPLES.is_dir(), reason=f"sample folder not available at the configured path: {SAMPLES}"
)


@requires_samples
def test_62xs_sample_variant_matrix_normalizes_to_two_variants_and_22_fields() -> None:
    path = SAMPLES / _SAMPLE_62XS
    if not path.exists():
        pytest.skip("62XS sample not present")
    with PptxHandler.open(path) as handler:
        table = handler.get_slide_elements_detailed(33).tables[0]
    result = normalize_variant_matrix(table)
    assert result.variant_keys == ("62XW", "62XS")
    assert len(result.fields) == 22
    assert not result.warnings
