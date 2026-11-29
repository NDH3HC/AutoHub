"""Opens a CR workbook (optionally password protected), extracts the embedded ECU Info Sheet, and parses it.

Decryption happens in memory; the embedded sheet is read from the decrypted package and nothing is written to disk.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterable
from pathlib import Path

import openpyxl

from app.core.ecu_info.errors import EcuInfoError
from app.core.ecu_info.grid import SheetGrid
from app.core.ecu_info.models import EcuInfoSheet
from app.core.ecu_info.parser import SHEET_NAME, ENGINE_FAMILY_SHEET, parse_factory_event, read_engine_family
from app.core.office import encrypted_office
from app.core.office.office_errors import (
    OfficeEncryptionRequired,
    OfficeFileUnreadable,
    OfficeFileUnsupported,
    OfficeOperationCancelled,
    OfficePasswordRejected,
)

_EMBEDDED_PREFIX = "xl/embeddings/"
_EMBEDDED_SUFFIXES = (".xlsx", ".xlsm")


def _plain_package(path: Path, candidates: Iterable[str]) -> bytes:
    """Plain workbook bytes; encrypted packages are decrypted in memory with the first matching candidate."""
    if not encrypted_office.is_encrypted(path):
        return path.read_bytes()
    try:
        return encrypted_office.decrypt_with_candidates(path, tuple(candidates))
    except OfficeEncryptionRequired as error:
        raise EcuInfoError("This CR workbook is password protected. Add a workbook password and try again.") from error
    except OfficePasswordRejected as error:
        raise EcuInfoError("None of the saved workbook passwords opened this CR workbook.") from error
    except (OfficeFileUnreadable, OfficeFileUnsupported) as error:
        raise EcuInfoError("This CR workbook could not be read. The file may be damaged.") from error
    except OfficeOperationCancelled as error:
        raise EcuInfoError("Reading was cancelled.") from error


def _embedded_workbook_bytes(package: bytes) -> bytes:
    """The single embedded workbook part that holds the ECU Info Sheet."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(package))
    except zipfile.BadZipFile as error:
        raise EcuInfoError("The CR workbook is not a readable Excel package.") from error
    parts = [
        name
        for name in archive.namelist()
        if name.startswith(_EMBEDDED_PREFIX) and name.lower().endswith(_EMBEDDED_SUFFIXES)
    ]
    for name in parts:
        data = archive.read(name)
        if _has_factory_event(data):
            return data
    raise EcuInfoError("No embedded ECU Info Sheet with a Factory_event sheet was found in this CR workbook.")


def _has_factory_event(data: bytes) -> bool:
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - any unreadable part is simply not the ECU Info Sheet
        return False
    try:
        return any(name.strip().casefold() == SHEET_NAME for name in workbook.sheetnames)
    finally:
        workbook.close()


def _engine_family(package: bytes) -> str:
    workbook = openpyxl.load_workbook(io.BytesIO(package), read_only=True, data_only=True)
    try:
        for name in workbook.sheetnames:
            if name.strip().casefold() == ENGINE_FAMILY_SHEET:
                return read_engine_family(_read_only_grid(workbook[name]))
        return ""
    finally:
        workbook.close()


def _read_only_grid(worksheet: object) -> SheetGrid:
    rows = [list(row) for row in worksheet.iter_rows(values_only=True)]
    return SheetGrid(rows, 1, 1)


def read_ecu_info_sheet(path: str | Path, candidates: Iterable[str] = ()) -> EcuInfoSheet:
    """Read the CR workbook at `path` and return its parsed ECU Info Sheet."""
    source = Path(path)
    package = _plain_package(source, candidates)
    embedded = _embedded_workbook_bytes(package)
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(embedded), data_only=True)
    except Exception as error:  # noqa: BLE001
        raise EcuInfoError("The embedded ECU Info Sheet could not be opened.") from error
    try:
        sheet_name = next(n for n in workbook.sheetnames if n.strip().casefold() == SHEET_NAME)
        grid = SheetGrid.from_openpyxl(workbook[sheet_name])
        engine_family = _engine_family(package)
        return parse_factory_event(grid, source_name=source.name, engine_family=engine_family)
    finally:
        workbook.close()
