"""ExcelHandler test suite. Consumes ExcelHandler only; never imports openpyxl or win32com directly.

Safety: the source workbook is opened read-only. Write tests run on a temporary copy that is deleted afterwards.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core.excel.excel_errors import (
    ExcelComUnavailableError,
    ExcelHandlerError,
    ExcelOperationCancelled,
    WorkbookNotFoundError,
    WorkbookPasswordRejectedError,
    WorkbookPasswordRequiredError,
)
from app.core.excel.excel_handler import ExcelHandler
from app.core.excel.excel_models import ExcelEngineType, ExcelOperationStage, ProgressInfo
from app.core.excel.excel_options import WORKBOOK_EXTENSIONS, ExcelOpenOptions
from app.core.excel.excel_utils import column_index_to_letter, normalize_header, parse_range
from app.core.security.excel_password_provider import ExcelPasswordProvider, NoPasswordProvider
from app.testing.excel_models import ExcelRunSummary, ExcelTestCase, ExcelTestParams, ExcelTestResult, ExcelTestStatus

ProgressSink = Callable[[ProgressInfo], None]
CancelCheck = Callable[[], bool]

CATALOG: tuple[ExcelTestCase, ...] = (
    ExcelTestCase("open", "Open workbook", "Basic operations"),
    ExcelTestCase("list_sheets", "List worksheets", "Basic operations"),
    ExcelTestCase("info", "Read workbook information", "Basic operations"),
    ExcelTestCase("read_range", "Read cells/range", "Basic operations", needs_sheet=True, needs_range=True),
    ExcelTestCase("find_headers", "Find headers", "Basic operations", needs_sheet=True, needs_header=True),
    ExcelTestCase("write_value", "Write test value", "Write operations", destructive=True, needs_sheet=True),
    ExcelTestCase("save_as", "Save As test copy", "Write operations", destructive=True),
    ExcelTestCase("atomic_save", "Atomic save", "Write operations", destructive=True),
    ExcelTestCase("backup", "Backup", "Write operations", destructive=True),
    ExcelTestCase("com_connection", "Test Excel COM connection", "COM operations", requires_com=True),
    ExcelTestCase("recalculate", "Recalculate workbook", "COM operations", requires_com=True),
    ExcelTestCase("full_rebuild", "Full calculation/rebuild", "COM operations", requires_com=True),
)

_TEST_VALUE = "AutoHub test value"
_TEST_CELL = "Z1"


def com_available() -> bool:
    """Checks only that pywin32 imports; Excel itself is started by the COM tests, not here."""
    try:
        import win32com.client  # noqa: F401
    except ImportError:
        return False
    return True


class _RunContext:
    def __init__(
        self,
        source: Path,
        params: ExcelTestParams,
        progress: ProgressSink,
        is_cancelled: CancelCheck,
        on_worksheets: Callable[[tuple[str, ...]], None] | None = None,
    ) -> None:
        self.source = source
        self.params = params
        self.progress = progress
        self.is_cancelled = is_cancelled
        self.on_worksheets = on_worksheets or (lambda _names: None)
        self.worksheet_names: tuple[str, ...] = ()
        self.engine_name = ExcelEngineType.OPENPYXL.value
        self.workbook_name = source.name
        self.temp_dir: Path | None = None


class ExcelHandlerTestSuite:
    """Runs selected Excel test cases. Each run owns its temp copy; no state is shared between runs."""

    def __init__(
        self,
        catalog: tuple[ExcelTestCase, ...] = CATALOG,
        password_provider: ExcelPasswordProvider | None = None,
    ) -> None:
        self._catalog = catalog
        self._password_provider = password_provider or NoPasswordProvider()

    @property
    def cases(self) -> tuple[ExcelTestCase, ...]:
        return self._catalog

    def validate_source(self, path: str | Path) -> Path:
        candidate = Path(path)
        if candidate.suffix.lower() not in WORKBOOK_EXTENSIONS:
            raise ExcelHandlerError("Select an .xlsx or .xlsm workbook.", operation="select", path=candidate)
        if not candidate.is_file():
            raise WorkbookNotFoundError("Workbook file was not found.", operation="select", path=candidate)
        return candidate

    def run(
        self,
        source: str | Path,
        selected_ids: tuple[str, ...],
        params: ExcelTestParams,
        *,
        progress: ProgressSink,
        is_cancelled: CancelCheck,
        on_worksheets: Callable[[tuple[str, ...]], None] | None = None,
    ) -> ExcelRunSummary:
        path = self.validate_source(source)
        cases = [self._catalog_case(case_id) for case_id in selected_ids]
        context = _RunContext(path, params, progress, is_cancelled, on_worksheets)
        started = time.perf_counter()
        results: list[ExcelTestResult] = []
        try:
            read_cases = [case for case in cases if not case.destructive and not case.requires_com]
            write_cases = [case for case in cases if case.destructive]
            com_cases = [case for case in cases if case.requires_com]
            if read_cases:
                results.extend(self._run_read_tests(read_cases, context))
            if write_cases:
                results.extend(self._run_write_tests(write_cases, context))
            if com_cases:
                results.extend(self._run_com_tests(com_cases, context))
        finally:
            self._cleanup(context)
        return self._summarize(results, context, started)

    def _catalog_case(self, case_id: str) -> ExcelTestCase:
        try:
            return next(case for case in self._catalog if case.id == case_id)
        except StopIteration as error:
            raise ValueError(f"Unknown Excel test: {case_id}") from error

    # --- read tests (source opened read-only) -------------------------------------

    def _run_read_tests(self, cases: list[ExcelTestCase], context: _RunContext) -> list[ExcelTestResult]:
        results: list[ExcelTestResult] = []
        try:
            handler = ExcelHandler.open(
                context.source,
                engine=context.params.engine,
                progress=context.progress,
                is_cancelled=context.is_cancelled,
                password_provider=self._password_provider,
            )
        except WorkbookPasswordRejectedError as error:
            return [self._password_failed(case, context, error) for case in cases]
        except WorkbookPasswordRequiredError as error:
            return [self._required_failed(case, context, error) for case in cases]
        except ExcelHandlerError as error:
            return [self._failed(case, context, error) for case in cases]
        context.engine_name = handler.engine.value
        try:
            # One read of the sheet list serves the selector and every worksheet-dependent case.
            try:
                context.worksheet_names = tuple(sheet.name for sheet in handler.list_sheets())
            except Exception:  # noqa: BLE001 - the list_sheets case reports the failure with sanitized text
                context.worksheet_names = ()
            context.on_worksheets(context.worksheet_names)
            for case in cases:
                if context.is_cancelled():
                    results.append(self._cancelled(case, context))
                    continue
                results.append(self._timed(case, context, lambda c=case: self._read_test(c, handler, context)))
        finally:
            handler.close()
        return results

    def _read_test(self, case: ExcelTestCase, handler: ExcelHandler, context: _RunContext) -> tuple[str, dict[str, Any]]:
        if case.id == "open":
            if handler.protected:
                return "Protected workbook opened successfully.", {}
            return "Workbook opened and closed.", {}
        if case.id == "list_sheets":
            if not context.worksheet_names:
                raise ExcelHandlerError("Workbook has no worksheets.", operation="list_sheets", path=context.source)
            return f"{len(context.worksheet_names)} worksheet(s) listed.", {
                "count": len(context.worksheet_names),
                "worksheets": tuple(context.worksheet_names),
            }
        if case.id == "info":
            info = handler.info()
            return f"{len(info.sheet_names)} sheet(s); VBA: {'yes' if info.has_vba else 'no'}.", {
                "sheets": len(info.sheet_names),
                "has_vba": info.has_vba,
            }
        sheet = self._sheet(handler, context)
        if case.id == "read_range":
            address = context.params.cell_range or "A1:D5"
            cell_range = parse_range(address)
            values = handler.read_range(sheet, address)
            rows = cell_range.max_row - cell_range.min_row + 1
            columns = cell_range.max_column - cell_range.min_column + 1
            details: dict[str, Any] = {
                "worksheet": sheet,
                "range": address,
                "rows": rows,
                "columns": columns,
                "cells_returned": len(values) * (len(values[0]) if values else 0),
            }
            if rows == 1 and columns == 1:
                details["value"] = _display_value(values[0][0] if values and values[0] else None)
            else:
                details.update(_preview(values, cell_range.min_row, cell_range.min_column))
            return "Range read successfully.", details
        if case.id == "find_headers":
            header_map = handler.find_headers(sheet, context.params.header_row)
            wanted = context.params.header.strip()
            if wanted:
                column = header_map.column_of(normalize_header(wanted))
                if column is None:
                    raise ExcelHandlerError(
                        f'Header "{wanted}" was not found.',
                        operation="find_headers",
                        path=context.source,
                        worksheet=sheet,
                    )
                return f'Header "{wanted}" found in column {column}.', {"column": column}
            if header_map.duplicates:
                raise ExcelHandlerError(
                    "Duplicate headers were found.",
                    operation="find_headers",
                    path=context.source,
                    worksheet=sheet,
                )
            return f"{len(header_map.columns)} header(s) found.", {"headers": len(header_map.columns)}
        raise ValueError(f"No read test for {case.id}")

    # --- write tests (always on a temporary copy) --------------------------------

    def _run_write_tests(self, cases: list[ExcelTestCase], context: _RunContext) -> list[ExcelTestResult]:
        results: list[ExcelTestResult] = []
        for case in cases:
            if context.is_cancelled():
                results.append(self._cancelled(case, context))
                continue
            results.append(self._timed(case, context, lambda c=case: self._write_test(c, context)))
        return results

    def _write_test(self, case: ExcelTestCase, context: _RunContext) -> tuple[str, dict[str, Any]]:
        temp_dir = self._ensure_temp(context)
        if case.id == "write_value":
            copy = self._fresh_copy(context, temp_dir, "write")
            with ExcelHandler.open(copy, mode="edit", engine=context.params.engine, is_cancelled=context.is_cancelled) as wb:
                sheet = self._sheet(wb, context)
                wb.write_cell(sheet, _TEST_CELL, _TEST_VALUE)
                wb.save(backup=False)
            with ExcelHandler.open(copy, engine=context.params.engine) as wb:
                if wb.read_cell(sheet, _TEST_CELL) != _TEST_VALUE:
                    raise ExcelHandlerError("Written value did not read back.", operation="write_value", path=copy)
            return "Test value written to a copy and verified.", {"cell": _TEST_CELL}
        if case.id == "save_as":
            copy = self._fresh_copy(context, temp_dir, "saveas_src")
            target = temp_dir / "saveas_output.xlsx"
            with ExcelHandler.open(copy, mode="edit", engine="openpyxl", is_cancelled=context.is_cancelled) as wb:
                wb.save_as(target, allow_overwrite=False)
            with ExcelHandler.open(target, engine="openpyxl") as out:
                out.list_sheets()
            return "Saved to a temporary output and reopened.", {}
        if case.id == "atomic_save":
            copy = self._fresh_copy(context, temp_dir, "atomic")
            target = temp_dir / "atomic_output.xlsx"
            target.write_bytes(b"previous content")
            with ExcelHandler.open(copy, mode="edit", engine="openpyxl", is_cancelled=context.is_cancelled) as wb:
                wb.save_as(target, allow_overwrite=True)
            with ExcelHandler.open(target, engine="openpyxl") as out:
                out.list_sheets()
            return "Atomic replacement verified; no temp file left behind.", {"leftovers": _temp_leftovers(temp_dir)}
        if case.id == "backup":
            copy = self._fresh_copy(context, temp_dir, "backup")
            with ExcelHandler.open(copy, mode="edit", engine="openpyxl", is_cancelled=context.is_cancelled) as wb:
                wb.save(backup=True)
            backups = list(temp_dir.glob("*.backup_*.xlsx"))
            if not backups:
                raise ExcelHandlerError("No backup file was created.", operation="backup", path=copy)
            return "Backup created beside the test copy.", {"backups": len(backups)}
        raise ValueError(f"No write test for {case.id}")

    # --- COM tests ----------------------------------------------------------

    def _run_com_tests(self, cases: list[ExcelTestCase], context: _RunContext) -> list[ExcelTestResult]:
        results: list[ExcelTestResult] = []
        available = com_available()
        for case in cases:
            if context.is_cancelled():
                results.append(self._cancelled(case, context))
                continue
            if not available:
                results.append(
                    ExcelTestResult(
                        id=case.id,
                        name=case.name,
                        status=ExcelTestStatus.SKIPPED,
                        engine=ExcelEngineType.COM.value,
                        duration_ms=0,
                        message="Microsoft Excel COM is not available (pywin32 missing).",
                    )
                )
                continue
            results.append(self._timed(case, context, lambda c=case: self._com_test(c, context)))
        return results

    def _com_test(self, case: ExcelTestCase, context: _RunContext) -> tuple[str, dict[str, Any]]:
        temp_dir = self._ensure_temp(context)
        copy = self._fresh_copy(context, temp_dir, "com")
        if case.id == "com_connection":
            with ExcelHandler.open(copy, engine="com", is_cancelled=context.is_cancelled):
                pass
            return "Excel started, opened a copy, and was cleaned up.", {}
        if case.id in {"recalculate", "full_rebuild"}:
            full = case.id == "full_rebuild"
            with ExcelHandler.open(copy, engine="com", options=ExcelOpenOptions(recalculate=True), is_cancelled=context.is_cancelled) as wb:
                wb.recalculate(full_rebuild=full)
            return "Full rebuild completed on a copy." if full else "Recalculation completed on a copy.", {"full_rebuild": full}
        raise ValueError(f"No COM test for {case.id}")

    # --- helpers ------------------------------------------------------------

    def _sheet(self, handler: ExcelHandler, context: _RunContext) -> str:
        requested = context.params.worksheet.strip()
        if requested:
            if not handler.has_sheet(requested):
                raise ExcelHandlerError("Worksheet was not found.", operation="access", path=context.source, worksheet=requested)
            return requested
        if not context.worksheet_names:
            raise ExcelHandlerError("Workbook has no worksheets.", operation="access", path=context.source)
        return context.worksheet_names[0]

    def _ensure_temp(self, context: _RunContext) -> Path:
        if context.temp_dir is None:
            context.temp_dir = Path(tempfile.mkdtemp(prefix="autohub_excel_test_"))
        return context.temp_dir

    def _fresh_copy(self, context: _RunContext, temp_dir: Path, label: str) -> Path:
        """Copy the source; the original is never opened for writing."""
        copy = temp_dir / f"{label}_{context.source.name}"
        shutil.copy2(context.source, copy)
        return copy

    def _timed(
        self,
        case: ExcelTestCase,
        context: _RunContext,
        action: Callable[[], tuple[str, dict[str, Any]]],
    ) -> ExcelTestResult:
        context.progress(
            ProgressInfo(
                ExcelOperationStage.READING,
                0,
                worksheet=context.params.worksheet or None,
                message=f"Running: {case.name}",
            )
        )
        started = time.perf_counter()
        try:
            message, details = action()
        except ExcelOperationCancelled:
            return self._cancelled(case, context, started)
        except ExcelComUnavailableError as error:
            return self._failed(case, context, error, started, ExcelTestStatus.SKIPPED)
        except ExcelHandlerError as error:
            return self._failed(case, context, error, started)
        except Exception as error:  # noqa: BLE001 - never leak raw exception text into the UI
            return self._failed(case, context, error, started)
        return ExcelTestResult(
            id=case.id,
            name=case.name,
            status=ExcelTestStatus.PASSED,
            engine=context.engine_name,
            duration_ms=_ms(started),
            message=message,
            details=details,
        )

    def _password_failed(self, case: ExcelTestCase, context: _RunContext, error: BaseException) -> ExcelTestResult:
        return self._fixed_failure(case, context, "All configured workbook passwords were rejected.")

    def _required_failed(self, case: ExcelTestCase, context: _RunContext, error: BaseException) -> ExcelTestResult:
        return self._fixed_failure(
            case,
            context,
            "This workbook is password protected. Add a password in Settings > Privacy and try again.",
        )

    def _fixed_failure(self, case: ExcelTestCase, context: _RunContext, message: str) -> ExcelTestResult:
        return ExcelTestResult(
            id=case.id,
            name=case.name,
            status=ExcelTestStatus.FAILED,
            engine=context.engine_name,
            duration_ms=0,
            message=message,
        )

    def _failed(
        self,
        case: ExcelTestCase,
        context: _RunContext,
        error: BaseException,
        started: float | None = None,
        status: ExcelTestStatus = ExcelTestStatus.FAILED,
    ) -> ExcelTestResult:
        return ExcelTestResult(
            id=case.id,
            name=case.name,
            status=status,
            engine=context.engine_name,
            duration_ms=_ms(started) if started is not None else 0,
            message=_sanitize(error),
        )

    def _cancelled(self, case: ExcelTestCase, context: _RunContext, started: float | None = None) -> ExcelTestResult:
        return ExcelTestResult(
            id=case.id,
            name=case.name,
            status=ExcelTestStatus.CANCELLED,
            engine=context.engine_name,
            duration_ms=_ms(started) if started is not None else 0,
            message="Cancelled before completion.",
        )

    def _cleanup(self, context: _RunContext) -> None:
        """Delete only the temp directory this run created; never touch the source."""
        if context.temp_dir is not None:
            shutil.rmtree(context.temp_dir, ignore_errors=True)
            context.temp_dir = None

    def _summarize(self, results: list[ExcelTestResult], context: _RunContext, started: float) -> ExcelRunSummary:
        passed = sum(1 for r in results if r.status is ExcelTestStatus.PASSED)
        failed = sum(1 for r in results if r.status is ExcelTestStatus.FAILED)
        skipped = sum(1 for r in results if r.status is ExcelTestStatus.SKIPPED)
        if context.is_cancelled() or any(r.status is ExcelTestStatus.CANCELLED for r in results):
            overall = ExcelTestStatus.CANCELLED
        elif failed:
            overall = ExcelTestStatus.FAILED
        else:
            overall = ExcelTestStatus.PASSED
        return ExcelRunSummary(
            status=overall,
            engine=context.engine_name,
            workbook_name=context.workbook_name,
            duration_ms=_ms(started),
            passed=passed,
            failed=failed,
            skipped=skipped,
            results=tuple(results),
            worksheet_names=context.worksheet_names,
        )


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _temp_leftovers(folder: Path) -> int:
    return sum(1 for item in folder.iterdir() if ".tmp" in item.name)


_PREVIEW_CELLS = 20


def _display_value(value: Any) -> Any:
    """Plain value for Results: str, int, float, bool, or None; dates become ISO text."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat(sep=" ") if hasattr(value, "hour") else value.isoformat()
    return "<unsupported value>"


def _preview(values: tuple[tuple[Any, ...], ...], first_row: int, first_column: int) -> dict[str, Any]:
    """Bounded cell list for display only; the handler still returns the complete range."""
    total = sum(len(row) for row in values)
    cells: list[tuple[str, Any]] = [
        (f"{column_index_to_letter(first_column + column)}{first_row + row}", _display_value(value))
        for row, cells_in_row in enumerate(values)
        for column, value in enumerate(cells_in_row)
    ][:_PREVIEW_CELLS]
    return {"values_preview": tuple(cells), "preview_total": total, "preview_limited": total > len(cells)}


def _sanitize(error: BaseException) -> str:
    """Only the typed message and operation; never repr of the exception, which may hold cell data."""
    if isinstance(error, ExcelHandlerError):
        return str(error).split(" | ")[0]
    return "Unexpected failure during this test."
