"""Typed MasterSheet models: detected structure, classified rows and cells. No Excel objects, no Qt.

Column identity comes from header text (group and leaf), never from the Excel column letter. A cell carries its raw
value, its display value, its formula text when it has one, and its source coordinate, so nothing is lost on read.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RowType(str, Enum):
    HEADER = "HEADER"
    TEMPLATE = "TEMPLATE"
    EXAMPLE = "EXAMPLE"
    DATA = "DATA"
    IMPLEMENTATION = "IMPLEMENTATION"
    COMPARISON = "COMPARISON"
    EMPTY = "EMPTY"
    UNKNOWN = "UNKNOWN"


class ValueType(str, Enum):
    TEXT = "TEXT"
    DATE = "DATE"
    NUMBER = "NUMBER"
    LINK = "LINK"
    FORMULA = "FORMULA"
    BLANK = "BLANK"
    OTHER = "OTHER"


@dataclass(frozen=True, slots=True)
class MasterSheetColumn:
    """One worksheet column, identified by its group and leaf header text."""

    index: int  # 1-based absolute column number
    group_name: str
    display_name: str
    key: str  # normalized identity: "group|leaf", casefolded, whitespace-collapsed
    editable: bool
    is_known: bool  # True when the leaf header is one of the typed business fields
    source_header_rows: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class MasterSheetCell:
    """One cell: raw and display values, formula text, hyperlink, and where it lives in the workbook."""

    row: int
    column: int
    column_key: str
    raw_value: Any
    display_value: str
    formula: str = ""
    cached_value: Any = None
    hyperlink: str = ""
    value_type: ValueType = ValueType.BLANK
    number_format: str = ""
    editable: bool = False
    merged_range: str | None = None
    merged_origin_coordinate: str | None = None
    is_merged_origin: bool = False
    is_merged_continuation: bool = False

    @property
    def coordinate(self) -> str:
        return f"{column_letter(self.column)}{self.row}"


def column_letter(index: int) -> str:
    """Excel column letters for a 1-based index: 1 -> A, 27 -> AA."""
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


@dataclass(frozen=True, slots=True)
class MasterSheetRow:
    row_number: int
    row_type: RowType
    hidden: bool
    cells: tuple[MasterSheetCell, ...]

    def cell(self, column_key: str) -> MasterSheetCell | None:
        return next((c for c in self.cells if c.column_key == column_key), None)


@dataclass(frozen=True, slots=True)
class MasterSheetRecordGroup:
    """One logical variant: its REQ, IMPL and COMPARISON physical rows. A missing row is None, never a synthetic row."""

    record_key: str
    req_row: int | None
    impl_row: int | None
    comparison_row: int | None
    part_number: str = ""
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def physical_rows(self) -> tuple[int, ...]:
        return tuple(r for r in (self.req_row, self.impl_row, self.comparison_row) if r is not None)

    @property
    def complete(self) -> bool:
        return None not in (self.req_row, self.impl_row, self.comparison_row)


@dataclass(frozen=True, slots=True)
class MasterSheetModel:
    """One detected MasterSheet worksheet."""

    sheet_name: str
    header_rows: tuple[int, ...]
    columns: tuple[MasterSheetColumn, ...]
    rows: tuple[MasterSheetRow, ...]
    first_data_row: int
    last_row: int
    record_groups: tuple[MasterSheetRecordGroup, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def rows_of(self, *types: RowType) -> tuple[MasterSheetRow, ...]:
        return tuple(row for row in self.rows if row.row_type in types)

    def column(self, key: str) -> MasterSheetColumn | None:
        return next((c for c in self.columns if c.key == key), None)


@dataclass(frozen=True, slots=True)
class WorkbookSummary:
    source_name: str
    sheet_names: tuple[str, ...]
    master_sheet_name: str
    unsupported_parts: tuple[str, ...] = ()
