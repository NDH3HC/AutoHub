"""MasterSheet detection on the real template, 6SAY and 62XS workbooks. Read-only: nothing is written.

Each workbook is copied to a temporary folder before it is opened, so the source files are never touched.
"""

from __future__ import annotations

import shutil
import warnings
from pathlib import Path

import openpyxl
import pytest

from app.core.ecu_info.grid import SheetGrid
from app.core.mastersheet.detection import (
    KNOWN_FIELDS,
    business_key,
    classify_rows,
    detect_layout,
    find_master_sheet,
)
from app.core.mastersheet.models import RowType

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "data" / "samples" / "MasterSheet"
TEMPLATES = ROOT / "data" / "templates"
SIX_SAY = SAMPLES / "Honda_6SAY_Container_MasterSheet_r01.xlsx"
SIX_TWO_XS = SAMPLES / "Honda_62XS_Container_MasterSheet_r02.xlsx"
TEMPLATE = TEMPLATES / "Honda_xxxx_Container_MasterSheet_r02.xlsx"


def _copy(source: Path, tmp_path: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    return target


def _grid(path: Path, sheet: str) -> SheetGrid:
    """Plain values plus merged-area lookup, the same shape the ECU Info reader uses. Values only; read-only."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb[sheet]
        areas: dict[tuple[int, int], tuple[int, int, int, int]] = {}
        for merged in ws.merged_cells.ranges:
            area = (merged.min_row, merged.min_col, merged.max_row, merged.max_col)
            for row in range(merged.min_row, merged.max_row + 1):
                for col in range(merged.min_col, merged.max_col + 1):
                    areas[(row, col)] = area
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        grid = SheetGrid(rows, 1, 1, lambda row, col: areas.get((row, col)))
        hidden = {r for r, d in ws.row_dimensions.items() if d.hidden}
        wb.close()
    return grid, hidden


def _types(path: Path, sheet: str) -> tuple[dict[int, RowType], object]:
    grid, _hidden = _grid(path, sheet)
    layout = detect_layout(grid)
    types = classify_rows(grid, layout, layout.leaf_row + 1, grid.last_row)
    return types, layout


# --- sheet alias ---------------------------------------------------------------------

def test_master_sheet_alias_is_found_among_real_sheet_names() -> None:
    assert find_master_sheet(["Revision", "WorkFlow", "MasterSheet", "Q&A", "Appendix"]) == "MasterSheet"
    assert find_master_sheet(["WorkFlow_Detail", "Master sheet", "Q&A", "Term", "Hist"]) == "Master sheet"


def test_no_master_sheet_alias_returns_none() -> None:
    assert find_master_sheet(["Revision", "FormB"]) is None


def test_ambiguous_aliases_return_none() -> None:
    assert find_master_sheet(["Master sheet", "MasterSheet"]) is None


# --- header hierarchy ----------------------------------------------------------------

@pytest.mark.parametrize(
    ("source", "sheet"),
    [(SIX_SAY, "Master sheet"), (SIX_TWO_XS, "Master sheet"), (TEMPLATE, "MasterSheet")],
    ids=["6SAY", "62XS", "template"],
)
def test_leaf_row_is_row_seven_on_every_real_family(tmp_path: Path, source: Path, sheet: str) -> None:
    grid, _ = _grid(_copy(source, tmp_path), sheet)
    assert detect_layout(grid).leaf_row == 7


@pytest.mark.parametrize(
    ("source", "sheet"),
    [(SIX_SAY, "Master sheet"), (SIX_TWO_XS, "Master sheet"), (TEMPLATE, "MasterSheet")],
    ids=["6SAY", "62XS", "template"],
)
def test_known_business_columns_are_found_by_header_text(tmp_path: Path, source: Path, sheet: str) -> None:
    grid, _ = _grid(_copy(source, tmp_path), sheet)
    layout = detect_layout(grid)
    keys = {business_key(c) for c in layout.columns if c.is_known}
    for required in ("project_name", "project_no", "sop", "customer_event_purpose", "dwg_no", "variant_info"):
        assert required in keys, f"{required} not found in {source.name}"


def test_project_name_is_under_general_info_group(tmp_path: Path) -> None:
    grid, _ = _grid(_copy(SIX_SAY, tmp_path), "Master sheet")
    layout = detect_layout(grid)
    project = next(c for c in layout.columns if business_key(c) == "project_name")
    assert project.group_name == "General info"
    assert project.display_name == "Project name"


def test_comparison_result_is_under_execution_phase_review(tmp_path: Path) -> None:
    grid, _ = _grid(_copy(SIX_SAY, tmp_path), "Master sheet")
    layout = detect_layout(grid)
    comparison = next(c for c in layout.columns if c.display_name.startswith("[Comparison Result]"))
    assert comparison.group_name == "Execution Phase Review"


def test_unknown_column_is_kept_as_generic_and_not_editable(tmp_path: Path) -> None:
    grid, _ = _grid(_copy(SIX_SAY, tmp_path), "Master sheet")
    layout = detect_layout(grid)
    generic = [c for c in layout.columns if not c.is_known]
    assert generic, "a real sheet has many headers outside the business set"
    assert all(not c.editable for c in generic)


def test_same_group_and_leaf_text_gets_distinct_keys(tmp_path: Path) -> None:
    grid, _ = _grid(_copy(SIX_TWO_XS, tmp_path), "Master sheet")
    keys = [c.key for c in detect_layout(grid).columns]
    assert len(keys) == len(set(keys))


# --- row classification --------------------------------------------------------------

@pytest.mark.parametrize(
    ("source", "sheet"),
    [(SIX_SAY, "Master sheet"), (SIX_TWO_XS, "Master sheet"), (TEMPLATE, "MasterSheet")],
    ids=["6SAY", "62XS", "template"],
)
def test_example_and_template_rows_are_classified_on_every_family(tmp_path: Path, source: Path, sheet: str) -> None:
    types, _ = _types(_copy(source, tmp_path), sheet)
    assert types[8] is RowType.EXAMPLE
    assert types[9] is RowType.EXAMPLE
    assert types[10] is RowType.TEMPLATE


@pytest.mark.parametrize(("source", "sheet"), [(SIX_SAY, "Master sheet"), (SIX_TWO_XS, "Master sheet")], ids=["6SAY", "62XS"])
def test_first_real_variant_is_req_then_impl_then_comparison(tmp_path: Path, source: Path, sheet: str) -> None:
    types, _ = _types(_copy(source, tmp_path), sheet)
    assert types[11] is RowType.DATA
    assert types[12] is RowType.IMPLEMENTATION
    assert types[13] is RowType.COMPARISON


def test_template_has_no_variant_rows_only_template_and_example(tmp_path: Path) -> None:
    types, _ = _types(_copy(TEMPLATE, tmp_path), "MasterSheet")
    variant_rows = [r for r, t in types.items() if t in (RowType.DATA, RowType.IMPLEMENTATION, RowType.COMPARISON)]
    assert variant_rows == []
    assert types[10] is RowType.TEMPLATE


def test_comparison_rows_are_hidden_in_the_real_families(tmp_path: Path) -> None:
    grid, hidden = _grid(_copy(SIX_SAY, tmp_path), "Master sheet")
    assert 13 in hidden


def test_62xs_has_many_req_impl_triples(tmp_path: Path) -> None:
    types, _ = _types(_copy(SIX_TWO_XS, tmp_path), "Master sheet")
    reqs = [r for r, t in types.items() if t is RowType.DATA]
    impls = [r for r, t in types.items() if t is RowType.IMPLEMENTATION]
    assert len(reqs) >= 10 and len(reqs) == len(impls)


def test_no_row_is_unknown_on_the_real_6say_sheet(tmp_path: Path) -> None:
    types, _ = _types(_copy(SIX_SAY, tmp_path), "Master sheet")
    unknown = [r for r, t in types.items() if t is RowType.UNKNOWN]
    assert unknown == [], f"unclassified rows on 6SAY: {unknown}"
