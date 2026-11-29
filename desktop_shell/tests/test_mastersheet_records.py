"""Record grouping (REQ, IMPL, COMPARISON) on the real workbooks, and incomplete groups on a synthetic grid.

Real workbooks are copied to a temporary folder first. The synthetic grid never touches a file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.ecu_info.grid import SheetGrid
from app.core.mastersheet.detection import classify_rows, detect_layout, group_records
from app.core.mastersheet.models import RowType
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS, TEMPLATE, _copy, _grid

_HEADER = [
    None,
    None,
    "No.",
    "Date",
    "Requirement or Implementation?",
    "Project name",
    "Project No",
    "SOP",
    "Customer Event Purpose",
    "Webflow No. with Link",
    "DWG NO. (I14229_numCompID_CA)",
    "Bosch SW part No./Container No.",
    "Variant info",
]


def _synthetic(*body: list[object]) -> SheetGrid:
    """A small grid shaped like the MasterSheet: group header rows 5 and 6, leaf row 7, then the body."""
    rows: list[list[object]] = [[None] * 13 for _ in range(4)]
    rows.append([None] * 13)  # row 5
    rows.append([None] * 13)  # row 6
    rows.append(list(_HEADER))  # row 7
    rows.extend(list(r) for r in body)
    return SheetGrid(rows, 1, 1)


def _row(mark: str, part: str = "") -> list[object]:
    row: list[object] = [None] * 13
    row[2] = 1
    row[4] = mark
    row[11] = part
    return row


def _record_groups(path: Path, sheet: str):
    grid, _ = _grid(path, sheet)
    layout = detect_layout(grid)
    types = classify_rows(grid, layout, layout.leaf_row + 1, grid.last_row)
    return group_records(grid, layout, types)


# --- real workbooks ----------------------------------------------------------------

def test_6say_has_seven_complete_records_with_physical_rows(tmp_path: Path) -> None:
    groups = _record_groups(_copy(SIX_SAY, tmp_path), "Master sheet")
    complete = [g for g in groups if g.complete]
    assert len(complete) == 7
    assert all(g.req_row < g.impl_row < g.comparison_row for g in complete)
    assert all(g.warnings == () for g in complete)


def test_6say_first_record_keeps_its_physical_rows(tmp_path: Path) -> None:
    groups = _record_groups(_copy(SIX_SAY, tmp_path), "Master sheet")
    first = groups[0]
    assert (first.req_row, first.impl_row, first.comparison_row) == (11, 12, 13)
    assert first.record_key == "REQ:11"


def test_62xs_has_eighteen_complete_records(tmp_path: Path) -> None:
    groups = _record_groups(_copy(SIX_TWO_XS, tmp_path), "Master sheet")
    assert len(groups) == 18
    assert all(g.complete for g in groups)


def test_comparison_row_is_part_of_the_record_even_though_hidden(tmp_path: Path) -> None:
    groups = _record_groups(_copy(SIX_SAY, tmp_path), "Master sheet")
    assert all(g.comparison_row is not None for g in groups)


def test_template_produces_no_records(tmp_path: Path) -> None:
    assert _record_groups(_copy(TEMPLATE, tmp_path), "MasterSheet") == ()


def test_record_identity_is_unique_per_record(tmp_path: Path) -> None:
    groups = _record_groups(_copy(SIX_TWO_XS, tmp_path), "Master sheet")
    keys = [g.record_key for g in groups]
    assert len(keys) == len(set(keys))


# --- incomplete groups on a synthetic grid -------------------------------------------

def test_complete_triple_on_synthetic_grid() -> None:
    grid = _synthetic(_row("REQ", "PART-A"), _row("IMPL"), _row("CMP"))
    layout = detect_layout(grid)
    types = classify_rows(grid, layout, layout.leaf_row + 1, grid.last_row)
    [group] = group_records(grid, layout, types)
    assert group.complete
    assert group.physical_rows == (8, 9, 10)
    assert group.part_number == "PART-A"
    assert group.warnings == ()


def test_missing_comparison_row_is_kept_as_none_with_a_warning() -> None:
    grid = _synthetic(_row("REQ", "PART-B"), _row("IMPL"))
    layout = detect_layout(grid)
    types = classify_rows(grid, layout, layout.leaf_row + 1, grid.last_row)
    [group] = group_records(grid, layout, types)
    assert group.impl_row == 9
    assert group.comparison_row is None
    assert not group.complete
    assert any("no COMPARISON row" in w for w in group.warnings)


def test_missing_implementation_row_keeps_the_comparison_row_and_warns() -> None:
    grid = _synthetic(_row("REQ", "PART-C"), _row("CMP"))
    layout = detect_layout(grid)
    types = classify_rows(grid, layout, layout.leaf_row + 1, grid.last_row)
    [group] = group_records(grid, layout, types)
    assert group.req_row == 8
    assert group.impl_row is None
    assert group.comparison_row == 9
    assert group.physical_rows == (8, 9)
    assert any("no IMPL row" in w for w in group.warnings)


def test_no_synthetic_row_number_is_ever_invented() -> None:
    grid = _synthetic(_row("REQ", "PART-D"))
    layout = detect_layout(grid)
    types = classify_rows(grid, layout, layout.leaf_row + 1, grid.last_row)
    [group] = group_records(grid, layout, types)
    assert group.physical_rows == (8,)


def test_two_variants_are_two_groups_with_their_own_rows() -> None:
    grid = _synthetic(
        _row("REQ", "PART-E"),
        _row("IMPL"),
        _row("CMP"),
        _row("REQ", "PART-F"),
        _row("IMPL"),
        _row("CMP"),
    )
    layout = detect_layout(grid)
    types = classify_rows(grid, layout, layout.leaf_row + 1, grid.last_row)
    groups = group_records(grid, layout, types)
    assert [g.physical_rows for g in groups] == [(8, 9, 10), (11, 12, 13)]
    assert [g.part_number for g in groups] == ["PART-E", "PART-F"]
