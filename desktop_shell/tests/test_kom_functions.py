"""KoM Functions and ECU variants: titles, multi-row headers, merged headers, repeated labels, raw values, provenance.

Synthetic tables only. Sample-backed variant counts are checked when the sample folder exists.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.kom.functions_matrix import is_functions_title, normalize_functions
from app.core.pptx.pptx_handler import PptxHandler

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "KoM"
_SAMPLE_6WZX = "6WZX Development Requirement Document for Kick Off Meeting _rev05.pptx"
_SAMPLE_6SAAMMC = "6SAAMMC Development Requirement Document for Kick Off Meeting 20250127\u3000Toss.pptx"

# Three header rows: variant codes in row 0 (merged across two columns), descriptions in row 1, sub-labels in row 2.
# Header label cells in columns 0-1 are spanned over the header rows, as in the verified tables.
MULTI_HEADER = [
    ["Classification", "Functions", "", "NP1 1.2 PFI", "", "6AAB"],
    ["", "", "", "6SAA", "", "AP2"],
    ["", "", "", "S", "VX", "S"],
    ["Engine", "Start", "", "X", "-", "O"],
    ["Engine", "Stop", "", "", "?", "X"],
    ["Diagnostics", "Start", "", "X", "X", "-"],
]
MULTI_HEADER_MERGES = [(0, 0, 2, 0), (0, 1, 2, 1), (0, 3, 0, 4), (1, 3, 1, 4)]
# Same function name under two categories. Header label cells are spanned over the header rows.
REPEATED_FUNCTION = [
    ["Classification", "Functions", "", "A1"],
    ["", "", "", "S"],
    ["Engine", "Idle", "", "X"],
    ["Fuel", "Idle", "", "-"],
]
REPEATED_FUNCTION_MERGES = [(0, 0, 1, 0), (0, 1, 1, 1)]


def _deck(tmp_path: Path, rows: list[list[str]], merges: list[tuple[int, int, int, int]] = (), title: str | None = None) -> Path:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    if title:
        box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(8), Inches(0.5))
        box.text_frame.text = title
    shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(0.5), Inches(1.2), Inches(9), Inches(3))
    table = shape.table
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    for r0, c0, r1, c1 in merges:
        table.cell(r0, c0).merge(table.cell(r1, c1))
    path = tmp_path / "functions.pptx"
    prs.save(str(path))
    return path


def _matrix(tmp_path: Path, rows, merges=()):
    with PptxHandler.open(_deck(tmp_path, rows, merges)) as handler:
        return normalize_functions(handler.get_slide_elements_detailed(1).tables[0])


# --- titles ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "title",
    [
        "Vehicle (Major) Functions and ECU variant overview",
        "Vehicle (Major) Functions and ECU Variant Overview",
        "VEHICLE (MAJOR) FUNCTIONS AND ECU VARIANT OVERVIEW",
        "ECU Variant Overview",
    ],
)
def test_title_capitalization_variants_are_recognized(title: str) -> None:
    assert is_functions_title(title)


def test_unrelated_title_is_not_a_functions_title() -> None:
    assert not is_functions_title("Scope of Development Work")


# --- variants -------------------------------------------------------------------------

def test_variant_codes_in_first_header_row_become_variants(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, MULTI_HEADER, merges=MULTI_HEADER_MERGES)
    paths = [v.header_components for v in matrix.variants]
    assert ("NP1 1.2 PFI", "6SAA", "S") in paths
    assert ("NP1 1.2 PFI", "6SAA", "VX") in paths
    assert ("6AAB", "AP2", "S") in paths


def test_merged_header_value_is_inherited_once_per_column_not_duplicated(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, MULTI_HEADER, merges=MULTI_HEADER_MERGES)
    first = next(v for v in matrix.variants if v.header_components == ("NP1 1.2 PFI", "6SAA", "S"))
    assert first.header_components.count("NP1 1.2 PFI") == 1


def test_repeated_sub_labels_stay_distinct_variants(tmp_path: Path) -> None:
    rows = [
        ["Classification", "Functions", "", "NP1 1.2 PFI", "", ""],
        ["", "", "", "S", "VX", "S"],
        ["Engine", "Start", "", "X", "X", "-"],
    ]
    matrix = _matrix(tmp_path, rows, merges=[(0, 3, 0, 5)])
    keys = [v.normalized_key for v in matrix.variants]
    assert len(keys) == len(set(keys)) == 3
    assert sum(1 for v in matrix.variants if v.header_components[-1] == "S") == 2


def test_variant_keeps_source_cells_for_its_header(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, MULTI_HEADER, merges=MULTI_HEADER_MERGES)
    variant = matrix.variants[0]
    assert variant.source_column == 3
    assert all(cell.column == 3 for cell in variant.source_cells)


# --- cells and raw values -------------------------------------------------------------

def test_raw_values_including_unknown_symbols_are_preserved(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, MULTI_HEADER, merges=MULTI_HEADER_MERGES)
    values = {c.raw_value for c in matrix.cells}
    assert {"X", "-", "O", "?"}.issubset(values)


def test_unknown_symbol_gets_no_interpreted_meaning(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, MULTI_HEADER, merges=MULTI_HEADER_MERGES)
    unknown = [c for c in matrix.cells if c.raw_value == "?"]
    assert unknown and all(c.raw_value == "?" for c in unknown)
    assert not any(hasattr(c, "meaning") or hasattr(c, "available") for c in matrix.cells)


def test_category_is_inherited_from_merged_category_cell(tmp_path: Path) -> None:
    rows = [
        ["Classification", "Functions", "", "A1"],
        ["", "", "", "S"],
        ["Engine", "Start", "", "X"],
        ["", "Stop", "", "O"],
    ]
    matrix = _matrix(tmp_path, rows, merges=[(2, 0, 3, 0)])
    stop = [c for c in matrix.cells if c.function_name == "Stop"]
    assert stop and all(c.category == "Engine" for c in stop)


def test_repeated_function_names_under_different_categories_are_kept(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, REPEATED_FUNCTION, merges=REPEATED_FUNCTION_MERGES)
    idle = [c for c in matrix.cells if c.function_name == "Idle"]
    assert {c.category for c in idle} == {"Engine", "Fuel"}
    assert len(idle) == 2


# --- variant-oriented view and provenance -----------------------------------------------

def test_variant_oriented_view_keeps_raw_value_per_function(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, REPEATED_FUNCTION, merges=REPEATED_FUNCTION_MERGES)
    key = matrix.variants[0].normalized_key
    entries = matrix.variant_view[key]
    assert {(e.function_name, e.raw_value) for e in entries} == {("Idle", "X"), ("Idle", "-")}


def test_every_cell_keeps_slide_row_and_column_provenance(tmp_path: Path) -> None:
    matrix = _matrix(tmp_path, REPEATED_FUNCTION, merges=REPEATED_FUNCTION_MERGES)
    for cell in matrix.cells:
        assert cell.source_cell.slide_number == 1
        assert cell.source_cell.row >= 2


# --- sample-backed --------------------------------------------------------------------

requires_samples = pytest.mark.skipif(
    not SAMPLES.is_dir(), reason=f"sample folder not available at the configured path: {SAMPLES}"
)


@requires_samples
def test_6wzx_sample_functions_has_three_variants() -> None:
    path = SAMPLES / _SAMPLE_6WZX
    if not path.exists():
        pytest.skip("6WZX sample not present")
    with PptxHandler.open(path) as handler:
        table = handler.get_slide_elements_detailed(67).tables[0]
    matrix = normalize_functions(table)
    assert len(matrix.variants) == 3
    assert len({v.normalized_key for v in matrix.variants}) == 3


@requires_samples
def test_6saammc_sample_functions_has_nine_variants_under_one_group() -> None:
    path = SAMPLES / _SAMPLE_6SAAMMC
    if not path.exists():
        pytest.skip("6SAAMMC sample not present")
    with PptxHandler.open(path) as handler:
        table = handler.get_slide_elements_detailed(58).tables[0]
    matrix = normalize_functions(table)
    assert len(matrix.variants) == 9
    assert all(v.header_components[:2] == ("NP1 1.2 PFI", "6SAA") for v in matrix.variants)
    assert len({v.normalized_key for v in matrix.variants}) == 9
