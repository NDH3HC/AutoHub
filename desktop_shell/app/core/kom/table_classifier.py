"""Structural classification of a detailed table into a KoM block type. Pure functions over cell text, no wording rules.

Classes decide only from shape: which row and column carry text, which carry numbers, and whether a header row exists.
Unknown shapes return GENERIC_TABLE rather than being forced into a class.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.kom.models import BlockType
from app.core.pptx.pptx_detailed_models import DetailedTableInfo

_NUMERIC = re.compile(r"^[\d.,%+\-\s]+$")
_TIMING = re.compile(r"^\d{2}\.\d{1,2}[A-Z]{0,3}$")


@dataclass(frozen=True, slots=True)
class TableShape:
    block_type: BlockType
    layout_type: str
    header_row: int | None
    reason: str


def _is_text(value: str) -> bool:
    return bool(value) and bool(re.search(r"[^\W\d_]", value)) and not _NUMERIC.match(value)


def _is_numeric(value: str) -> bool:
    return bool(value) and bool(_NUMERIC.match(value))


_YEAR = re.compile(r"^(19|20)\d{2}$")
_DAY = re.compile(r"^\d{1,2}$")


def _is_date_axis(rows: list[list[str]]) -> bool:
    """Year tokens in row 0 and day numbers in row 1 across most filled cells: a timeline, not a specification."""
    if len(rows) < 2:
        return False
    row0 = [v for v in rows[0] if v]
    row1 = [v for v in rows[1] if v]
    if len(row0) < 2 or len(row1) < 4:
        return False
    year_share = sum(1 for v in row0 if _YEAR.match(v)) / len(row0)
    day_share = sum(1 for v in row1 if _DAY.match(v)) / len(row1)
    return year_share >= 0.5 and day_share >= 0.8


def classify_table(table: DetailedTableInfo) -> TableShape:
    """Decide the block type from structure. Returns the evidence in `reason` for diagnostics."""
    rows = [[table.cell(r, c).normalized_text for c in range(table.columns)] for r in range(table.rows)]
    if table.rows == 0 or table.columns == 0:
        return TableShape(BlockType.GENERIC_TABLE, "empty-table", None, "no rows or columns")

    if table.rows >= 2 and _is_date_axis(rows):
        return TableShape(BlockType.GENERIC_TABLE, "schedule-axis", None, "year and day-number header rows; a timeline")

    numeric_cells = sum(1 for row in rows for v in row if _is_numeric(v))
    total = sum(1 for row in rows for v in row if v)
    if table.rows == 1 and numeric_cells >= max(3, total - 1) and total:
        return TableShape(BlockType.GENERIC_TABLE, "timing-strip", None, "single numeric row; not a specification")
    if total and all(_TIMING.match(v) or _is_numeric(v) for row in rows for v in row if v) and table.rows <= 3:
        return TableShape(BlockType.GENERIC_TABLE, "timing-grid", None, "timing or schedule values only")

    first_row = rows[0]
    text_in_first_row = [v for v in first_row[1:] if _is_text(v)]
    first_col_text = [row[0] for row in rows if row[0]]
    first_col_text_count = sum(1 for v in first_col_text if _is_text(v))

    if (
        table.columns >= 3
        and len(text_in_first_row) >= 2
        and first_col_text_count >= max(2, table.rows - 2)
        and not first_row[0]
    ):
        return TableShape(
            BlockType.VARIANT_MATRIX,
            "variant-matrix-header-row",
            0,
            "empty corner cell, text variant headers in row 0, text labels down column 0",
        )

    if table.columns == 2 and first_col_text_count >= 2:
        return TableShape(
            BlockType.LABEL_VALUE,
            "label-value-pairs",
            None,
            "two columns, text labels in column 0",
        )

    if table.rows >= 2 and len(text_in_first_row) >= 2 and table.columns >= 2:
        merged_header = any(table.cell(0, c).is_merge_origin or table.cell(0, c).is_spanned for c in range(table.columns))
        if merged_header:
            return TableShape(
                BlockType.GENERIC_TABLE,
                "merged-header",
                None,
                "row 0 has merged cells; single header row not reliable",
            )
        return TableShape(BlockType.ROW_TABLE, "explicit-column-headers", 0, "text headers in row 0")

    return TableShape(BlockType.GENERIC_TABLE, "unclassified", None, "no confident structural class")


def block_type_name(block_type: BlockType) -> str:
    return block_type.value
