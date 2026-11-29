"""Plain data models returned by the Excel layer; they never expose openpyxl or COM objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ExcelEngineType(str, Enum):
    OPENPYXL = "openpyxl"
    COM = "com"
    AUTO = "auto"


class ExcelOperationStage(str, Enum):
    OPENING = "Opening workbook"
    READING = "Reading worksheet"
    PROCESSING = "Processing rows"
    WRITING = "Writing changes"
    RECALCULATING = "Recalculating"
    SAVING = "Saving"
    CLEANING_UP = "Cleaning up"


@dataclass(frozen=True, slots=True)
class CellAddress:
    row: int
    column: int


@dataclass(frozen=True, slots=True)
class CellRange:
    """A 1-based, inclusive rectangular range such as B4:D10."""

    min_row: int
    min_column: int
    max_row: int
    max_column: int

    def __post_init__(self) -> None:
        if self.min_row < 1 or self.min_column < 1:
            raise ValueError("Excel rows and columns start at 1.")
        if self.max_row < self.min_row or self.max_column < self.min_column:
            raise ValueError("Range end must not precede its start.")


@dataclass(frozen=True, slots=True)
class WorksheetInfo:
    name: str
    max_row: int
    max_column: int
    is_hidden: bool


@dataclass(frozen=True, slots=True)
class WorkbookInfo:
    path_name: str
    engine: ExcelEngineType
    sheet_names: tuple[str, ...]
    has_vba: bool


@dataclass(frozen=True, slots=True)
class HeaderMap:
    """Normalized header name to 1-based column index for one worksheet row."""

    header_row: int
    columns: dict[str, int]
    duplicates: tuple[str, ...] = ()

    def column_of(self, name: str) -> int | None:
        return self.columns.get(name)


@dataclass(frozen=True, slots=True)
class ProgressInfo:
    stage: ExcelOperationStage
    percent: int
    worksheet: str | None = None
    processed_rows: int = 0
    total_rows: int | None = None
    message: str = ""


@dataclass(frozen=True, slots=True)
class OperationResult:
    operation: str
    engine: ExcelEngineType
    duration_seconds: float
    row_count: int = 0
    destination: str | None = None
    backup_path: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
