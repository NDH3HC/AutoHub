"""Default Excel engine built on openpyxl; it never calculates formulas and never returns openpyxl objects."""

from __future__ import annotations

import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from app.core.excel.excel_errors import (
    ExcelHandlerError,
    ExcelOperationCancelled,
    UnsupportedWorkbookError,
    WorkbookCorruptedError,
    WorkbookLockedError,
    WorkbookNotFoundError,
    WorkbookPasswordRequiredError,
    WorksheetNotFoundError,
)
from app.core.excel.excel_models import CellRange, ExcelEngineType, WorkbookInfo, WorksheetInfo
from app.core.excel.excel_options import ExcelOpenOptions
from app.core.excel.excel_utils import parse_cell_address, parse_range

CancelCheck = Callable[[], bool]


class OpenPyxlEngine:
    """Owns one openpyxl workbook for one operation. Not thread-safe; create one per worker."""

    engine_type = ExcelEngineType.OPENPYXL

    def __init__(self, path: Path, options: ExcelOpenOptions, is_cancelled: CancelCheck) -> None:
        self._path = path
        self._options = options
        self._is_cancelled = is_cancelled
        self._workbook: Workbook | None = None
        self._has_vba = path.suffix.lower() == ".xlsm"

    @property
    def path(self) -> Path:
        return self._path

    def open(self) -> None:
        if not self._path.exists():
            raise WorkbookNotFoundError("Workbook file was not found.", operation="open", path=self._path)
        if self._options.password is not None:
            raise WorkbookPasswordRequiredError(
                "Password-protected workbooks are not supported by the openpyxl engine. "
                "Use engine='com' with a password, or remove the protection.",
                operation="open",
                path=self._path,
            )
        read_only = not self._options.editable
        keep_vba = self._options.keep_vba and self._has_vba
        try:
            self._workbook = openpyxl.load_workbook(
                self._path,
                read_only=read_only,
                data_only=self._options.data_only,
                keep_vba=keep_vba,
                keep_links=self._options.keep_links,
            )
        except InvalidFileException as error:
            raise UnsupportedWorkbookError(
                "File is not a supported Excel workbook.", operation="open", path=self._path
            ) from error
        except zipfile.BadZipFile as error:
            raise WorkbookCorruptedError(
                "Workbook package is damaged and cannot be read.", operation="open", path=self._path
            ) from error
        except PermissionError as error:
            raise WorkbookLockedError(
                "Workbook is locked or access is denied. Close it in Excel and retry.",
                operation="open",
                path=self._path,
            ) from error
        except OSError as error:
            raise WorkbookLockedError(
                "Workbook could not be opened.", operation="open", path=self._path
            ) from error
        except (KeyError, ValueError, TypeError) as error:
            raise WorkbookCorruptedError(
                "Workbook content is invalid and cannot be parsed.", operation="open", path=self._path
            ) from error

    def close(self) -> None:
        if self._workbook is not None:
            self._workbook.close()
            self._workbook = None

    def info(self) -> WorkbookInfo:
        wb = self._require()
        return WorkbookInfo(
            path_name=str(self._path),
            engine=ExcelEngineType.OPENPYXL,
            sheet_names=tuple(wb.sheetnames),
            has_vba=self._has_vba,
        )

    def list_sheets(self) -> tuple[WorksheetInfo, ...]:
        wb = self._require()
        return tuple(
            WorksheetInfo(
                name=ws.title,
                max_row=ws.max_row or 0,
                max_column=ws.max_column or 0,
                is_hidden=ws.sheet_state != "visible",
            )
            for ws in wb.worksheets
        )

    def has_sheet(self, name: str) -> bool:
        return name in self._require().sheetnames

    def read_cell(self, sheet: str, address: str) -> Any:
        ws = self._worksheet(sheet)
        row, column = parse_cell_address(address)
        return ws.cell(row=row, column=column).value

    def read_row_values(self, sheet: str, row: int, min_column: int = 1, max_column: int | None = None) -> tuple[Any, ...]:
        ws = self._worksheet(sheet)
        width = max_column if max_column is not None else ws.max_column
        for values in ws.iter_rows(min_row=row, max_row=row, min_col=min_column, max_col=width, values_only=True):
            return tuple(values)
        return ()

    def iter_rows(
        self,
        sheet: str,
        *,
        min_row: int = 1,
        max_row: int | None = None,
        min_col: int = 1,
        max_col: int | None = None,
        values_only: bool = True,
        skip_empty: bool = False,
    ) -> Iterator[tuple[int, Any]]:
        """Yield (row_number, row) lazily. Checks cancellation on every row, so large sheets stop promptly."""
        ws = self._worksheet(sheet)
        for offset, row in enumerate(
            ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col, values_only=values_only)
        ):
            self._raise_if_cancelled("iter_rows", sheet)
            if skip_empty and _is_blank(row):
                continue
            yield min_row + offset, row

    def read_range(self, sheet: str, address: str) -> tuple[tuple[Any, ...], ...]:
        ws = self._worksheet(sheet)
        cell_range = parse_range(address)
        return tuple(
            tuple(row)
            for row in ws.iter_rows(
                min_row=cell_range.min_row,
                max_row=cell_range.max_row,
                min_col=cell_range.min_column,
                max_col=cell_range.max_column,
                values_only=True,
            )
        )

    def used_row_count(self, sheet: str) -> int:
        return self._worksheet(sheet).max_row or 0

    def write_cell(self, sheet: str, address: str, value: Any) -> None:
        self._require_editable("write_cell")
        ws = self._worksheet(sheet)
        row, column = parse_cell_address(address)
        if (row, column) in _merged_secondary_cells(ws):
            raise ExcelHandlerError(
                "Target cell is part of a merged range and cannot be written directly.",
                operation="write_cell",
                path=self._path,
                worksheet=sheet,
            )
        ws.cell(row=row, column=column).value = value

    def write_range(self, sheet: str, address: str, values: tuple[tuple[Any, ...], ...]) -> None:
        self._require_editable("write_range")
        ws = self._worksheet(sheet)
        cell_range: CellRange = parse_range(address)
        protected = _merged_secondary_cells(ws)
        for row_offset, row_values in enumerate(values):
            self._raise_if_cancelled("write_range", sheet)
            for col_offset, value in enumerate(row_values):
                target = (cell_range.min_row + row_offset, cell_range.min_column + col_offset)
                if target in protected:
                    continue
                ws.cell(row=target[0], column=target[1]).value = value

    def save(self, destination: Path) -> None:
        self._require_editable("save")
        wb = self._require()
        if self._has_vba and not self._options.keep_vba:
            raise ExcelHandlerError(
                "Saving this .xlsm would drop its VBA macros. Open it with keep_vba=True.",
                operation="save",
                path=destination,
            )
        try:
            wb.save(destination)
        except PermissionError as error:
            raise WorkbookLockedError(
                "Destination is locked by another program.", operation="save", path=destination
            ) from error
        except OSError as error:
            raise ExcelHandlerError(
                "Workbook could not be written to the destination.", operation="save", path=destination
            ) from error

    def _require(self) -> Workbook:
        if self._workbook is None:
            raise ExcelHandlerError("Workbook is not open.", operation="access", path=self._path)
        return self._workbook

    def _raise_if_cancelled(self, operation: str, sheet: str) -> None:
        if self._is_cancelled():
            raise ExcelOperationCancelled("Operation was cancelled.", operation=operation, path=self._path, worksheet=sheet)

    def _require_editable(self, operation: str) -> None:
        if not self._options.editable:
            raise ExcelHandlerError(
                "Workbook was opened read-only. Open it with editable=True to modify it.",
                operation=operation,
                path=self._path,
            )

    def _worksheet(self, name: str) -> Worksheet:
        wb = self._require()
        if name not in wb.sheetnames:
            raise WorksheetNotFoundError("Worksheet was not found.", operation="access", path=self._path, worksheet=name)
        ws = wb[name]
        # Read-only workbooks return ReadOnlyWorksheet, which is not a Worksheet subclass; chartsheets have no cells.
        if not hasattr(ws, "iter_rows"):
            raise WorksheetNotFoundError("Worksheet was not found.", operation="access", path=self._path, worksheet=name)
        return ws  # type: ignore[return-value]


def _is_blank(row: tuple[Any, ...]) -> bool:
    return all(value is None or (isinstance(value, str) and not value.strip()) for value in row)


def _merged_secondary_cells(ws: Worksheet) -> frozenset[tuple[int, int]]:
    """Non-anchor cells inside merged ranges; writing there would corrupt the merge."""
    if ws.parent is not None and getattr(ws.parent, "read_only", False):
        return frozenset()
    cells: set[tuple[int, int]] = set()
    for merged in ws.merged_cells.ranges:
        for row in range(merged.min_row, merged.max_row + 1):
            for column in range(merged.min_col, merged.max_col + 1):
                if (row, column) != (merged.min_row, merged.min_col):
                    cells.add((row, column))
    return frozenset(cells)
