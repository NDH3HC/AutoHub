"""Microsoft Excel COM engine (pywin32). Used only when engine rules require the installed Excel application."""

from __future__ import annotations

import gc
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core.excel.encrypted_verifier import is_encrypted as _is_encrypted
from app.core.excel.excel_logging import logger
from app.core.excel.excel_errors import (
    ExcelComUnavailableError,
    ExcelHandlerError,
    ExcelOperationCancelled,
    MacroExecutionError,
    WorkbookLockedError,
    WorkbookNotFoundError,
    WorkbookPasswordRequiredError,
    WorksheetNotFoundError,
)
from app.core.excel.excel_models import ExcelEngineType, WorkbookInfo, WorksheetInfo
from app.core.excel.excel_options import ExcelOpenOptions

CancelCheck = Callable[[], bool]


_EXCEL_ERRORS: dict[int, str] = {
    -2146826281: "#DIV/0!",
    -2146826246: "#N/A",
    -2146826259: "#NAME?",
    -2146826288: "#NULL!",
    -2146826252: "#NUM!",
    -2146826265: "#REF!",
    -2146826273: "#VALUE!",
}


def _plain(value: Any) -> Any:
    """Plain Python cell value: Excel error codes become their text, and nothing returned is a COM object."""
    if value is None or isinstance(value, (str, bool, float)):
        return value
    if isinstance(value, int):
        return _EXCEL_ERRORS.get(value, value)
    if hasattr(value, "year") and hasattr(value, "month"):
        return value
    return str(value)


def _import_com() -> tuple[Any, Any]:
    """Import pywin32 lazily so AutoHub starts and openpyxl works without it."""
    try:
        import pythoncom
        import win32com.client as win32
    except ImportError as error:
        raise ExcelComUnavailableError(
            "COM engine requires pywin32 on Windows. Install it or use engine='openpyxl'.",
            operation="com_init",
        ) from error
    return pythoncom, win32


class ComEngine:
    """Owns one Excel.Application session for one thread. Never shared across threads."""

    engine_type = ExcelEngineType.COM

    def __init__(self, path: Path, options: ExcelOpenOptions, is_cancelled: CancelCheck) -> None:
        self._path = path
        self._options = options
        self._is_cancelled = is_cancelled
        self._pythoncom: Any = None
        self._com_initialized = False
        self._app: Any = None
        self._workbook: Any = None
        self._owns_app = False
        self._saved_settings: dict[str, Any] = {}

    def __enter__(self) -> ComEngine:
        self._pythoncom, _ = _import_com()
        self._pythoncom.CoInitialize()
        self._com_initialized = True
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()

    @property
    def owns_application(self) -> bool:
        return self._owns_app

    def open(self) -> None:
        if not self._path.exists():
            raise WorkbookNotFoundError("Workbook file was not found.", operation="open", path=self._path)
        self._app = self._acquire_application()
        try:
            self._apply_settings()
            # A protected workbook is never looked up in another Excel; it is always opened in the private instance.
            self._workbook = (None if _is_encrypted(self._path) else self._find_open_workbook()) or self._open_file()
        except ExcelHandlerError:
            self._quit_quietly()
            raise
        except Exception as error:
            self._quit_quietly()
            raise WorkbookLockedError(
                "Workbook could not be opened in Excel. Check that it is not corrupted or in use.",
                operation="open",
                path=self._path,
            ) from error

    def recalculate(self, full_rebuild: bool = False) -> None:
        self._require_open("recalculate")
        self._raise_if_cancelled("recalculate")
        if full_rebuild:
            self._workbook.Application.CalculateFullRebuild()
        else:
            self._workbook.Application.Calculate()

    def run_macro(self, macro_name: str) -> None:
        self._require_open("run_macro")
        if self._path.suffix.lower() != ".xlsm":
            raise MacroExecutionError(
                "Macros can only run from .xlsm workbooks.", operation="run_macro", path=self._path
            )
        self._raise_if_cancelled("run_macro")
        qualified = f"'{self._workbook.Name}'!{macro_name}"
        try:
            self._app.Run(qualified)
        except Exception as error:
            raise MacroExecutionError(
                "The requested macro failed to run.", operation="run_macro", path=self._path
            ) from error

    def info(self) -> WorkbookInfo:
        self._require_open("info")
        return WorkbookInfo(
            path_name=str(self._path),
            engine=ExcelEngineType.COM,
            sheet_names=self.sheet_names(),
            has_vba=self._path.suffix.lower() == ".xlsm",
        )

    def close(self) -> None:
        self.release()

    def sheet_names(self) -> tuple[str, ...]:
        self._require_open("list_sheets")
        names: list[str] = []
        for sheet in self._workbook.Worksheets:
            names.append(str(sheet.Name))
        return tuple(names)

    def read_value(self, sheet: str, address: str) -> Any:
        self._require_open("read_cell")
        return self._worksheet(sheet).Range(address).Value

    def list_sheets(self) -> tuple[WorksheetInfo, ...]:
        self._require_open("list_sheets")
        infos: list[WorksheetInfo] = []
        for index in range(1, int(self._workbook.Worksheets.Count) + 1):
            sheet = self._workbook.Worksheets(index)
            try:
                used = sheet.UsedRange
                infos.append(
                    WorksheetInfo(
                        name=str(sheet.Name),
                        max_row=int(used.Row + used.Rows.Count - 1),
                        max_column=int(used.Column + used.Columns.Count - 1),
                        is_hidden=int(sheet.Visible) != -1,
                    )
                )
            finally:
                sheet = None
        return tuple(infos)

    def has_sheet(self, name: str) -> bool:
        self._require_open("has_sheet")
        return any(info.name == name for info in self.list_sheets())

    def read_cell(self, sheet: str, address: str) -> Any:
        self._require_open("read_cell")
        worksheet = self._worksheet(sheet)
        try:
            return _plain(worksheet.Range(address).Value)
        finally:
            worksheet = None

    def read_range(self, sheet: str, address: str) -> tuple[tuple[Any, ...], ...]:
        """One COM call for the whole range; a single cell is normalized to the same 2-D shape."""
        self._require_open("read_range")
        worksheet = self._worksheet(sheet)
        try:
            data = worksheet.Range(address).Value
        finally:
            worksheet = None
        if not isinstance(data, tuple):
            return ((_plain(data),),)
        return tuple(tuple(_plain(value) for value in row) for row in data)

    def save(self, destination: Path) -> None:
        self._require_open("save")
        self._raise_if_cancelled("save")
        try:
            # FileFormat: 51 = xlOpenXMLWorkbook (.xlsx), 52 = xlOpenXMLWorkbookMacroEnabled (.xlsm).
            file_format = 52 if destination.suffix.lower() == ".xlsm" else 51
            self._workbook.SaveAs(str(destination), FileFormat=file_format)
        except Exception as error:
            raise WorkbookLockedError(
                "Excel could not save the workbook. Close it elsewhere and retry.",
                operation="save",
                path=destination,
            ) from error

    def close_workbook(self) -> None:
        if self._workbook is None:
            return
        try:
            self._workbook.Close(SaveChanges=False)
        except Exception:
            pass
        finally:
            self._workbook = None

    def release(self) -> None:
        """Restore settings, close the workbook, quit only if AutoHub owns Excel, then uninitialize COM."""
        try:
            self._restore_settings()
            self.close_workbook()
            self._quit_if_owned()
        finally:
            self._workbook = None
            self._app = None
            gc.collect()
            if self._com_initialized and self._pythoncom is not None:
                self._pythoncom.CoUninitialize()
                self._com_initialized = False

    def _acquire_application(self) -> Any:
        _, win32 = _import_com()
        # A protected workbook always gets a private instance; the user's Excel is never attached or changed.
        if self._options.use_existing_excel_instance and not _is_encrypted(self._path):
            try:
                app = win32.GetActiveObject("Excel.Application")
                self._owns_app = False
                return app
            except Exception:
                # No running Excel: fall through and create one that AutoHub owns.
                pass
        try:
            app = win32.DispatchEx("Excel.Application")
        except Exception as error:
            raise ExcelComUnavailableError(
                "Microsoft Excel could not be started. Check that Excel is installed.",
                operation="com_init",
            ) from error
        self._owns_app = True
        return app

    def _apply_settings(self) -> None:
        app = self._app
        desired: dict[str, Any] = {
            "Visible": self._options.visible,
            "DisplayAlerts": False,
            "ScreenUpdating": False,
            "EnableEvents": False,
            "AskToUpdateLinks": False,
        }
        for name, value in desired.items():
            try:
                self._saved_settings[name] = getattr(app, name)
                setattr(app, name, value)
            except Exception:
                # Some Excel builds reject a setting; leave it unchanged rather than guess.
                self._saved_settings.pop(name, None)

    def _restore_settings(self) -> None:
        if self._app is None:
            return
        for name, value in self._saved_settings.items():
            try:
                setattr(self._app, name, value)
            except Exception:
                pass
        self._saved_settings.clear()

    def _find_open_workbook(self) -> Any | None:
        """Attach to an already-open workbook only when the caller asked for an existing instance."""
        if not self._options.use_existing_excel_instance:
            return None
        target = str(self._path.resolve()).casefold()
        for book in self._app.Workbooks:
            if str(book.FullName).casefold() == target:
                return book
        return None

    def _open_file(self) -> Any:
        read_only = not self._options.editable
        kwargs: dict[str, Any] = {"ReadOnly": read_only, "UpdateLinks": 3 if self._options.update_links else 0}
        if self._options.password is not None:
            kwargs["Password"] = self._options.password
        elif _is_encrypted(self._path):
            # Excel would show its native password dialog here; refuse before Workbooks.Open is called.
            raise WorkbookPasswordRequiredError(
                "This workbook is password protected. Add a password in Settings > Privacy and try again.",
                operation="open",
                path=self._path,
            )
        try:
            return self._app.Workbooks.Open(str(self._path.resolve()), **kwargs)
        except Exception as error:
            if "password" in str(error).casefold():
                # A rejected supplied password is retryable; the retry loop decides what to do next.
                raise WorkbookPasswordRequiredError(
                    "Workbook is password-protected or the password was rejected.",
                    operation="open",
                    path=self._path,
                ) from error
            raise

    def _worksheet(self, name: str) -> Any:
        try:
            return self._workbook.Worksheets(name)
        except Exception as error:
            raise WorksheetNotFoundError(
                "Worksheet was not found.", operation="access", path=self._path, worksheet=name
            ) from error

    def _require_open(self, operation: str) -> None:
        if self._workbook is None:
            raise ExcelHandlerError("Workbook is not open.", operation=operation, path=self._path)

    def _raise_if_cancelled(self, operation: str) -> None:
        if self._is_cancelled():
            raise ExcelOperationCancelled("Operation was cancelled.", operation=operation, path=self._path)

    def _quit_quietly(self) -> None:
        """Failure paths: a cleanup error is logged, so it never replaces the original open error."""
        try:
            self._quit_if_owned()
        except ExcelHandlerError:
            logger.error("AutoHub's private Excel instance could not be closed during cleanup.")

    def _quit_if_owned(self) -> None:
        """Quit Excel only when AutoHub created it. A user-owned instance is never touched."""
        if self._app is not None and self._owns_app:
            try:
                self._app.Quit()
            except Exception as error:
                # Keep the reference and report it: a silent failure here leaves an orphaned EXCEL.EXE.
                raise WorkbookLockedError(
                    "AutoHub could not close its private Excel instance. Close it and retry.",
                    operation="cleanup",
                    path=self._path,
                ) from error
        self._app = None
        self._owns_app = False
