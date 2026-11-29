"""Typed Excel errors. They carry operation and path context but never cell values or secrets."""

from __future__ import annotations

from pathlib import Path


class ExcelHandlerError(Exception):
    """Base class for all Excel handling failures."""

    def __init__(
        self,
        message: str,
        *,
        operation: str = "",
        path: Path | str | None = None,
        worksheet: str | None = None,
    ) -> None:
        super().__init__(message)
        self.operation = operation
        self.path = str(path) if path is not None else None
        self.worksheet = worksheet

    def __str__(self) -> str:
        parts = [super().__str__()]
        if self.operation:
            parts.append(f"operation={self.operation}")
        if self.worksheet:
            parts.append(f"worksheet={self.worksheet}")
        if self.path:
            parts.append(f"path={Path(self.path).name}")
        return " | ".join(parts)


class WorkbookNotFoundError(ExcelHandlerError):
    """The workbook path does not exist."""


class UnsupportedWorkbookError(ExcelHandlerError):
    """The file extension or format is not supported by the selected engine."""


class WorkbookLockedError(ExcelHandlerError):
    """The workbook is open elsewhere or the file system denied access."""


class WorkbookCorruptedError(ExcelHandlerError):
    """The workbook package is not a readable Excel file."""


class WorkbookPasswordRequiredError(ExcelHandlerError):
    """The workbook is encrypted and no valid password was supplied."""


class WorkbookPasswordRejectedError(ExcelHandlerError):
    """Every candidate password was tried and none opened the workbook. Never names the password."""


class WorksheetNotFoundError(ExcelHandlerError):
    """A requested worksheet does not exist in the workbook."""


class HeaderNotFoundError(ExcelHandlerError):
    """A required header was not found in the worksheet."""


class DuplicateHeaderError(ExcelHandlerError):
    """A header name occurs more than once where uniqueness is required."""


class ExcelComUnavailableError(ExcelHandlerError):
    """COM was requested but Microsoft Excel or pywin32 is unavailable."""


class ExcelOperationCancelled(ExcelHandlerError):
    """The caller cancelled the operation; no partial output was committed."""


class ExcelSaveError(ExcelHandlerError):
    """Saving failed; the original destination file is preserved."""


class MacroExecutionError(ExcelHandlerError):
    """A macro requested through COM failed."""


class InvalidOptionsError(ExcelHandlerError):
    """The requested option combination is incompatible."""
