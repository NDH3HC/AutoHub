"""Structural classification of worksheets for HW Info. Structure decides validity; the sheet name only excludes.

A sheet is a data sheet only when it has a detected Honda part-number column, an S or B column, and valid rows.
Instruction-named sheets are excluded even when structurally valid, because their rows are examples.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.core.ecu_info.grid import SheetGrid
from app.core.hw_info import aliases as A
from app.core.hw_info.normalize import (
    b_pattern_matches,
    clean_identifier,
    honda_pattern_matches,
    s_pattern_matches,
)

_HEADER_SEARCH_ROWS = 60
_INSTRUCTION_SIGNALS = ("instruction", "instructions", "manual", "template", "example", "sample", "readme", "how to", "guide")
_INSTRUCTION_PATTERN = re.compile(
    r"(?<![a-z])(" + "|".join(re.escape(signal) for signal in _INSTRUCTION_SIGNALS) + r")(?![a-z])"
)


class SheetClass(Enum):
    DATA = "data"
    INSTRUCTION = "instruction"
    UNSUPPORTED = "unsupported"
    EMPTY = "empty"


@dataclass(frozen=True, slots=True)
class SheetLayout:
    header_row: int
    columns: dict[str, int]


@dataclass(frozen=True, slots=True)
class SheetReport:
    """Diagnostics for one sheet. Holds names, counts and reasons only, never cell content."""

    name: str
    classification: SheetClass
    header_row: int | None
    detected_fields: tuple[str, ...]
    valid_rows: int
    exclusion_reason: str | None


def normalized_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).replace("_", " ").replace("-", " ").casefold().split())


def has_instruction_name(name: str) -> bool:
    return bool(_INSTRUCTION_PATTERN.search(normalized_name(name)))


def detect_layout(grid: SheetGrid) -> SheetLayout | None:
    """The first header row naming a Honda part-number column and an S or B column."""
    last = min(grid.last_row, grid.first_row + _HEADER_SEARCH_ROWS)
    for row in range(grid.first_row, last + 1):
        columns: dict[str, int] = {}
        for col in range(grid.first_col, grid.last_col + 1):
            field = A.field_for_header(grid.value(row, col))
            if field is not None and field not in columns:
                columns[field] = col
        if A.HONDA in columns and (A.S_NUMBER in columns or A.B_NUMBER in columns):
            return SheetLayout(header_row=row, columns=columns)
    return None


def _valid_row_count(grid: SheetGrid, layout: SheetLayout) -> int:
    """Rows whose Honda value matches the part-number pattern and that carry an S or B value that matches its pattern."""
    count = 0
    for row in range(layout.header_row + 1, grid.last_row + 1):
        honda = clean_identifier(grid.merged_value(row, layout.columns[A.HONDA]))
        if not honda or not honda_pattern_matches(honda):
            continue
        s_value = clean_identifier(grid.merged_value(row, layout.columns[A.S_NUMBER])) if A.S_NUMBER in layout.columns else None
        b_value = clean_identifier(grid.merged_value(row, layout.columns[A.B_NUMBER])) if A.B_NUMBER in layout.columns else None
        if (s_value and s_pattern_matches(s_value)) or (b_value and b_pattern_matches(b_value)):
            count += 1
    return count


def classify_sheet(name: str, grid: SheetGrid) -> SheetReport:
    layout = detect_layout(grid)
    if layout is None:
        return SheetReport(name, SheetClass.UNSUPPORTED, None, (), 0, "no Honda part number and S/B column header")
    fields = tuple(sorted(layout.columns))
    valid = _valid_row_count(grid, layout)
    if valid == 0:
        return SheetReport(name, SheetClass.EMPTY, layout.header_row, fields, 0, "no row with a valid part number and S/B value")
    if has_instruction_name(name):
        return SheetReport(name, SheetClass.INSTRUCTION, layout.header_row, fields, valid, "instruction-named sheet; rows are examples")
    return SheetReport(name, SheetClass.DATA, layout.header_row, fields, valid, None)
