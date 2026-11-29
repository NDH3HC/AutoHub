"""Qt-free models for test cases and results. Messages are sanitized: no cell values, paths, or secrets."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ExcelTestStatus(str, Enum):
    PASSED = "Passed"
    FAILED = "Failed"
    SKIPPED = "Skipped"
    CANCELLED = "Cancelled"


@dataclass(frozen=True, slots=True)
class ExcelTestCase:
    id: str
    name: str
    group: str
    destructive: bool = False
    requires_com: bool = False
    needs_sheet: bool = False
    needs_range: bool = False
    needs_header: bool = False


@dataclass(frozen=True, slots=True)
class ExcelTestResult:
    id: str
    name: str
    status: ExcelTestStatus
    engine: str
    duration_ms: int
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ExcelTestParams:
    """Optional inputs; empty strings mean 'use the default'."""

    worksheet: str = ""
    cell_range: str = "A1:D5"
    header: str = ""
    header_row: int = 1
    engine: str = "auto"


@dataclass(frozen=True, slots=True)
class ExcelRunSummary:
    status: ExcelTestStatus
    engine: str
    workbook_name: str
    duration_ms: int
    passed: int
    failed: int
    skipped: int
    results: tuple[ExcelTestResult, ...]
    worksheet_names: tuple[str, ...] = ()
