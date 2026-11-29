"""Reads HW Info from an Excel workbook. Only structurally valid data sheets contribute records.

Container signatures decide encrypted, corrupt and unsupported files before any parsing. Row and column positions are
not fixed; columns are found by header alias and sheets are classified by structure (see sheet_classifier).
"""

from __future__ import annotations

import io
import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

from app.core.ecu_info.grid import SheetGrid
from app.core.hw_info import sheet_classifier as S
from app.core.hw_info.errors import (
    CorruptWorkbookError,
    HwInfoErrorCode,
    HwInfoReadError,
    PasswordProtectedWorkbookError,
    UnsupportedWorkbookError,
)
from app.core.hw_info.models import HwInfoRecord, HwInfoSourceType
from app.core.hw_info.records import build_record
from app.core.hw_info.sheet_classifier import SheetClass, SheetReport
from app.core.office import encrypted_office
from app.core.office.office_errors import (
    OfficeEncryptionRequired,
    OfficeFileUnreadable,
    OfficeFileUnsupported,
    OfficeOperationCancelled,
    OfficePasswordRejected,
)

_logger = logging.getLogger(__name__)
_EXCEL_SUFFIXES = (".xlsx", ".xlsm")
_ZIP_MAGIC = b"PK\x03\x04"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


@dataclass(frozen=True, slots=True)
class WorkbookReadResult:
    records: list[HwInfoRecord]
    warnings: list[str]
    sheet_reports: list[SheetReport] = field(default_factory=list)


def classify_container(data: bytes) -> HwInfoErrorCode | None:
    """None for a readable OOXML package; otherwise the failure code, decided by signature before any parsing."""
    if data.startswith(_OLE2_MAGIC):
        return HwInfoErrorCode.PASSWORD_PROTECTED
    if data.startswith(_ZIP_MAGIC):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                return None if "xl/workbook.xml" in archive.namelist() else HwInfoErrorCode.UNSUPPORTED
        except zipfile.BadZipFile:
            return HwInfoErrorCode.CORRUPT
    return HwInfoErrorCode.UNSUPPORTED


def plain_workbook_bytes(path: Path, candidates: tuple[str, ...]) -> bytes:
    """Workbook bytes; an encrypted package is decrypted in memory with the first matching saved candidate."""
    if not encrypted_office.is_encrypted(path):
        return path.read_bytes()
    try:
        return encrypted_office.decrypt_with_candidates(path, candidates)
    except OfficeEncryptionRequired as error:
        raise PasswordProtectedWorkbookError() from error
    except OfficePasswordRejected as error:
        raise HwInfoReadError(
            "None of the saved workbook passwords opened this file. Extract or decrypt it first.",
            HwInfoErrorCode.PASSWORD_REJECTED,
        ) from error
    except (OfficeFileUnreadable, OfficeFileUnsupported) as error:
        raise CorruptWorkbookError() from error
    except OfficeOperationCancelled as error:
        raise HwInfoReadError("Reading was cancelled.") from error


def parse_sheet(grid: SheetGrid, report: SheetReport, *, source_name: str, warnings: list[str]) -> list[HwInfoRecord]:
    """Records of one data sheet, read from the header row found by classification."""
    if report.classification is not SheetClass.DATA or report.header_row is None:
        return []
    layout = S.detect_layout(grid)
    if layout is None:
        return []
    records: list[HwInfoRecord] = []
    for row in range(layout.header_row + 1, grid.last_row + 1):
        cells = {name: grid.merged_value(row, col) for name, col in layout.columns.items()}
        record = build_record(
            cells,
            source_type=HwInfoSourceType.EXCEL,
            source_name=source_name,
            source_location=report.name,
            source_row=row,
            warnings=warnings,
        )
        if record is not None:
            records.append(record)
    return records


def parse_grid(grid: SheetGrid, *, source_name: str, sheet_name: str, warnings: list[str]) -> list[HwInfoRecord]:
    """Records of one sheet when it is a structurally valid data sheet; empty otherwise."""
    return parse_sheet(grid, S.classify_sheet(sheet_name, grid), source_name=source_name, warnings=warnings)


def read_excel_hw_info(path: str | Path, candidates: tuple[str, ...] = ()) -> tuple[list[HwInfoRecord], list[str]]:
    """Records and warnings from a workbook file."""
    source = Path(path)
    if source.suffix.lower() not in _EXCEL_SUFFIXES:
        raise UnsupportedWorkbookError()
    result = read_workbook(plain_workbook_bytes(source, candidates), source_name=source.name)
    return result.records, result.warnings


def read_excel_bytes(data: bytes, *, source_name: str) -> tuple[list[HwInfoRecord], list[str]]:
    """Records and warnings from workbook bytes."""
    result = read_workbook(data, source_name=source_name)
    return result.records, result.warnings


def read_workbook(data: bytes, *, source_name: str) -> WorkbookReadResult:
    """Classify the container, classify every sheet, and keep only the records of data sheets."""
    failure = classify_container(data)
    if failure is HwInfoErrorCode.PASSWORD_PROTECTED:
        raise PasswordProtectedWorkbookError()
    if failure is HwInfoErrorCode.CORRUPT:
        raise CorruptWorkbookError()
    if failure is HwInfoErrorCode.UNSUPPORTED:
        raise UnsupportedWorkbookError()
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as error:  # noqa: BLE001 - a package that passed the signature but still fails is corrupt
        raise CorruptWorkbookError() from error

    warnings: list[str] = []
    records: list[HwInfoRecord] = []
    reports: list[SheetReport] = []
    try:
        for sheet_name in workbook.sheetnames:
            grid = SheetGrid.from_openpyxl(workbook[sheet_name])
            report = S.classify_sheet(sheet_name, grid)
            reports.append(report)
            records.extend(parse_sheet(grid, report, source_name=source_name, warnings=warnings))
    finally:
        workbook.close()

    for report in reports:
        _logger.debug(
            "hw_info.sheet class=%s header_row=%s fields=%s valid_rows=%d reason=%s",
            report.classification.value,
            report.header_row,
            ",".join(report.detected_fields),
            report.valid_rows,
            report.exclusion_reason or "-",
        )
    instruction_sheets = [report.name for report in reports if report.classification is SheetClass.INSTRUCTION]
    if instruction_sheets:
        warnings.append("Excluded instruction sheet(s): " + ", ".join(instruction_sheets) + ".")
    if not records and not warnings:
        warnings.append("No data sheet with a Honda part number column and an S or B Number column was found.")
    return WorkbookReadResult(records=records, warnings=warnings, sheet_reports=reports)
