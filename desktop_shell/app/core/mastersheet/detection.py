"""Semantic MasterSheet detection: sheet alias, header hierarchy, table bounds and row classes. No Qt, no openpyxl.

Works on a grid of plain values with merged-area lookup (the same shape the ECU Info reader uses). Columns are
identified by header text, never by Excel letter. Only the leaf headers in KNOWN_FIELDS get a business key;
everything else is kept as a generic column.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.core.ecu_info.grid import SheetGrid
from app.core.mastersheet.models import MasterSheetColumn, MasterSheetRecordGroup, RowType

SHEET_ALIASES: tuple[str, ...] = ("master sheet", "mastersheet")
_HEADER_SEARCH_ROWS = 20
_MIN_HEADER_COLUMNS = 5

# Leaf header text (normalized) -> business key. Exact normalized match only; no fuzzy matching.
KNOWN_FIELDS: dict[str, str] = {
    "no.": "no",
    "date": "date",
    "requirement or implementation?": "requirement_or_implementation",
    "project name": "project_name",
    "project no": "project_no",
    "sop": "sop",
    "customer event purpose": "customer_event_purpose",
    "webflow no. with link": "webflow_no",
    "dwg no. (i14229_numcompid_ca)": "dwg_no",
    "bosch sw part no./container no.": "bosch_sw_container_no",
    "variant info": "variant_info",
    "ecu generation": "ecu_generation",
    "brand": "brand",
}
# Typed business fields a user may edit when the cell is a literal. Everything else is read-only.
EDITABLE_KEYS: frozenset[str] = frozenset(
    {
        "date",
        "requirement_or_implementation",
        "project_name",
        "project_no",
        "sop",
        "customer_event_purpose",
        "webflow_no",
        "dwg_no",
        "bosch_sw_container_no",
        "variant_info",
    }
)

_REQ_MARK = "REQ"
_IMPL_MARK = "IMPL"
_COMPARISON_MARK = "CMP"  # measured on the 6SAY and 62XS families: one CMP per IMPL row
_TEMPLATE_PREFIX = "template"
_EXAMPLE_MARK = "example"


def normalize_header(value: Any) -> str:
    """Trim, turn line breaks into spaces, collapse runs of whitespace and casefold. Original text is kept elsewhere."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return re.sub(r"\s+", " ", text).strip().casefold()


def display_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value).replace("\r", " ").replace("\n", " ")).strip()


def normalize_sheet_name(name: str) -> str:
    return re.sub(r"[\s_\-]+", " ", name).strip().casefold()


def find_master_sheet(sheet_names: list[str]) -> str | None:
    """The worksheet whose normalized name is a MasterSheet alias; None when there is no such sheet."""
    matches = [name for name in sheet_names if normalize_sheet_name(name) in SHEET_ALIASES]
    return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True, slots=True)
class HeaderLayout:
    header_rows: tuple[int, ...]  # leaf row is last
    leaf_row: int
    first_column: int
    last_column: int
    columns: tuple[MasterSheetColumn, ...]


def _leaf_row_score(grid: SheetGrid, row: int) -> int:
    """How many leaf headers the row holds. A MasterSheet leaf row has the known business headers in it."""
    known = 0
    for col in range(grid.first_col, grid.last_col + 1):
        if normalize_header(grid.value(row, col)) in KNOWN_FIELDS:
            known += 1
    return known


def find_leaf_row(grid: SheetGrid) -> int:
    """The leaf-header row: the row with the most known business headers, searched from the top."""
    best_row, best_score = 0, 0
    for row in range(grid.first_row, min(grid.last_row, grid.first_row + _HEADER_SEARCH_ROWS) + 1):
        score = _leaf_row_score(grid, row)
        if score > best_score:
            best_row, best_score = row, score
    if best_score < 2:
        raise LookupError("MasterSheet leaf header row was not found")
    return best_row


def _group_for_columns(grid: SheetGrid, leaf_row: int, group_rows: tuple[int, ...]) -> dict[int, str]:
    """Group label for every column: the nearest non-empty group header at or above each group row, via merges."""
    groups: dict[int, str] = {}
    for col in range(grid.first_col, grid.last_col + 1):
        label = ""
        for row in group_rows:
            text = display_text(grid.merged_value(row, col))
            if text:
                label = text
        groups[col] = label
    return groups


def detect_layout(grid: SheetGrid) -> HeaderLayout:
    """Columns from the leaf header row, grouped by the group header rows above it. Blank leaf cells are skipped."""
    leaf_row = find_leaf_row(grid)
    group_rows = tuple(range(max(grid.first_row, leaf_row - 3), leaf_row))
    group_by_col = _group_for_columns(grid, leaf_row, group_rows)

    leaf_cols = [
        col
        for col in range(grid.first_col, grid.last_col + 1)
        if display_text(grid.value(leaf_row, col))
    ]
    if len(leaf_cols) < _MIN_HEADER_COLUMNS:
        raise LookupError("MasterSheet header row has too few columns")

    columns: list[MasterSheetColumn] = []
    seen: dict[str, int] = {}
    for col in leaf_cols:
        leaf_text = display_text(grid.value(leaf_row, col))
        group = group_by_col.get(col, "")
        leaf_key = normalize_header(leaf_text)
        business = KNOWN_FIELDS.get(leaf_key)
        identity = f"{normalize_header(group)}|{leaf_key}"
        # Two columns with the same group and leaf text are still distinct physical columns.
        seen[identity] = seen.get(identity, 0) + 1
        key = identity if seen[identity] == 1 else f"{identity}#{seen[identity]}"
        columns.append(
            MasterSheetColumn(
                index=col,
                group_name=group,
                display_name=leaf_text,
                key=key,
                editable=business in EDITABLE_KEYS if business else False,
                is_known=business is not None,
                source_header_rows=(*group_rows, leaf_row),
            )
        )
    return HeaderLayout(
        header_rows=(*group_rows, leaf_row),
        leaf_row=leaf_row,
        first_column=leaf_cols[0],
        last_column=leaf_cols[-1],
        columns=tuple(columns),
    )


def business_key(column: MasterSheetColumn) -> str | None:
    """The business field name for a known column, else None (the column is generic)."""
    return KNOWN_FIELDS.get(normalize_header(column.display_name))


def _mark(grid: SheetGrid, row: int, layout: HeaderLayout) -> str:
    """The Requirement/Implementation mark (REQ, IMPL) of the row, from the column whose business key is that field."""
    for column in layout.columns:
        if business_key(column) == "requirement_or_implementation":
            return normalize_header(grid.merged_value(row, column.index)).upper()
    return ""


def _first_text(grid: SheetGrid, row: int, layout: HeaderLayout) -> str:
    return normalize_header(grid.merged_value(row, layout.first_column))


def _row_has_values(grid: SheetGrid, row: int, layout: HeaderLayout) -> bool:
    return any(
        display_text(grid.merged_value(row, col.index)) for col in layout.columns
    )


def classify_row(grid: SheetGrid, row: int, layout: HeaderLayout, previous: RowType | None) -> RowType:
    """One physical row's type from structural evidence. Order matters: explicit markers win over position."""
    if row <= layout.leaf_row:
        return RowType.HEADER
    if not _row_has_values(grid, row, layout):
        return RowType.EMPTY
    first = _first_text(grid, row, layout)
    if first.startswith(_TEMPLATE_PREFIX):
        return RowType.TEMPLATE
    if _EXAMPLE_MARK in first:
        return RowType.EXAMPLE
    mark = _mark(grid, row, layout)
    if mark == _REQ_MARK:
        return RowType.DATA
    if mark == _IMPL_MARK:
        return RowType.IMPLEMENTATION
    if mark == _COMPARISON_MARK:
        return RowType.COMPARISON
    # A third row with no mark, directly after an IMPL row, is still the comparison row of that variant.
    if previous is RowType.IMPLEMENTATION and not mark:
        return RowType.COMPARISON
    return RowType.UNKNOWN


def group_records(
    grid: SheetGrid,
    layout: HeaderLayout,
    types: dict[int, RowType],
) -> tuple[MasterSheetRecordGroup, ...]:
    """One group per REQ row, with the IMPL and COMPARISON rows that follow it. Physical row numbers are kept."""
    identity = next((c.index for c in layout.columns if business_key(c) == "bosch_sw_container_no"), None)
    groups: list[dict] = []
    open_group: dict | None = None
    for row in sorted(types):
        row_type = types[row]
        if row_type is RowType.DATA:
            part = display_text(grid.merged_value(row, identity)) if identity else ""
            open_group = {"req": row, "impl": None, "cmp": None, "part": part, "warnings": []}
            groups.append(open_group)
        elif row_type is RowType.IMPLEMENTATION and open_group is not None and open_group["impl"] is None:
            open_group["impl"] = row
        elif row_type is RowType.COMPARISON and open_group is not None and open_group["cmp"] is None:
            open_group["cmp"] = row
        elif row_type in (RowType.IMPLEMENTATION, RowType.COMPARISON):
            # An extra implementation or comparison row with no open record is kept as a warning, not attached.
            if open_group is not None:
                open_group["warnings"].append(f"extra {row_type.value} row {row} is not attached to a record")
            open_group = None
        elif row_type is RowType.UNKNOWN and open_group is not None:
            open_group = None
    result: list[MasterSheetRecordGroup] = []
    for group in groups:
        warnings = list(group["warnings"])
        for label, key in (("IMPL", "impl"), ("COMPARISON", "cmp")):
            if group[key] is None:
                warnings.append(f"record for row {group['req']} has no {label} row")
        result.append(
            MasterSheetRecordGroup(
                record_key=f"REQ:{group['req']}",
                req_row=group["req"],
                impl_row=group["impl"],
                comparison_row=group["cmp"],
                part_number=group["part"],
                warnings=tuple(warnings),
            )
        )
    return tuple(result)


def classify_rows(grid: SheetGrid, layout: HeaderLayout, first_row: int, last_row: int) -> dict[int, RowType]:
    """Classify each physical row in range, carrying the previous row's type for the comparison-row rule."""
    types: dict[int, RowType] = {}
    previous: RowType | None = None
    for row in range(first_row, last_row + 1):
        row_type = classify_row(grid, row, layout, previous)
        types[row] = row_type
        if row_type is not RowType.EMPTY:
            previous = row_type
    return types
