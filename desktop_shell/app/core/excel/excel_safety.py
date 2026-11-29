"""Excel save safety: delegates to the shared Office save helpers and keeps Excel's messages and error types."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.excel.excel_errors import ExcelSaveError, WorkbookLockedError
from app.core.office import office_safety
from app.core.office.office_errors import OfficeFileLocked, OfficeSaveError

_EXCEL_SUFFIXES = (".xlsx", ".xlsm")


@contextmanager
def write_lock(path: Path) -> Iterator[None]:
    """Serialize writes to one workbook within this process. Other paths are unaffected."""
    try:
        with office_safety.write_lock(path):
            yield
    except OfficeFileLocked as error:
        raise WorkbookLockedError(
            "Another AutoHub operation is already writing this workbook.",
            operation="save",
            path=path,
        ) from error


def create_backup(source: Path, backup_dir: Path | None = None) -> Path:
    try:
        return office_safety.create_backup(source, backup_dir)
    except OfficeSaveError as error:
        raise ExcelSaveError(_backup_message(source), operation="backup", path=source) from error


def _backup_message(source: Path) -> str:
    if not source.exists():
        return "Nothing to back up; the source file does not exist."
    return "Backup could not be created."


def validate_destination(destination: Path, *, allow_overwrite: bool) -> None:
    if destination.suffix.lower() not in _EXCEL_SUFFIXES:
        raise ExcelSaveError("Destination must be an .xlsx or .xlsm file.", operation="save", path=destination)
    try:
        office_safety.validate_destination(destination, allowed_suffixes=_EXCEL_SUFFIXES, allow_overwrite=allow_overwrite)
    except OfficeSaveError as error:
        raise ExcelSaveError(str(error), operation="save", path=destination) from error


def temp_path_for(destination: Path) -> Path:
    return office_safety.temp_path_for(destination)


def replace_atomically(temp: Path, destination: Path) -> None:
    try:
        office_safety.replace_atomically(temp, destination)
    except OfficeFileLocked as error:
        raise WorkbookLockedError(
            "Destination is locked by another program; the original file was kept.",
            operation="save",
            path=destination,
        ) from error
    except OfficeSaveError as error:
        raise ExcelSaveError(
            "Destination could not be replaced; the original file was kept.",
            operation="save",
            path=destination,
        ) from error


def remove_quietly(temp: Path | None) -> None:
    office_safety.remove_quietly(temp)
