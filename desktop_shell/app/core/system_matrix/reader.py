"""Opens a CR workbook (optionally password protected), finds the embedded System Matrix, and parses it.

Decryption happens in memory; the embedded workbook is read from the decrypted package and nothing is written to disk.
An embedded workbook is accepted only when its own sheets identify it as a System Matrix (a matrix sheet and an
ECUID matrix sheet). When several embedded workbooks match, the reader fails rather than picking one.
"""

from __future__ import annotations

import io
import logging
import zipfile
from collections.abc import Iterable
from pathlib import Path

import openpyxl

from app.core.ecu_info.grid import SheetGrid
from app.core.office import encrypted_office
from app.core.office.office_errors import (
    OfficeEncryptionRequired,
    OfficeFileUnreadable,
    OfficeFileUnsupported,
    OfficeOperationCancelled,
    OfficePasswordRejected,
)
from app.core.system_matrix import parser
from app.core.system_matrix.errors import SystemMatrixError
from app.core.system_matrix.models import SystemMatrixWorkbook

_logger = logging.getLogger(__name__)
_EMBEDDED_PREFIX = "xl/embeddings/"
_EMBEDDED_SUFFIXES = (".xlsx", ".xlsm")


def _plain_package(path: Path, candidates: Iterable[str]) -> bytes:
    """Plain workbook bytes; encrypted packages are decrypted in memory with the first matching candidate."""
    if not encrypted_office.is_encrypted(path):
        return path.read_bytes()
    try:
        return encrypted_office.decrypt_with_candidates(path, tuple(candidates))
    except OfficeEncryptionRequired as error:
        raise SystemMatrixError("This CR workbook is password protected. Add a workbook password and try again.") from error
    except OfficePasswordRejected as error:
        raise SystemMatrixError("None of the saved workbook passwords opened this CR workbook.") from error
    except (OfficeFileUnreadable, OfficeFileUnsupported) as error:
        raise SystemMatrixError("This CR workbook could not be read. The file may be damaged.") from error
    except OfficeOperationCancelled as error:
        raise SystemMatrixError("Reading was cancelled.") from error


def _has_attachments_sheet(package: bytes) -> bool:
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(package), read_only=True, data_only=True)
    except Exception as error:  # noqa: BLE001 - any unreadable package is reported the same way
        raise SystemMatrixError("The CR workbook is not a readable Excel package.") from error
    try:
        return any(parser.normalize(name) == "attachments" for name in workbook.sheetnames)
    finally:
        workbook.close()


def _embedded_candidates(package: bytes) -> list[tuple[str, bytes]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(package))
    except zipfile.BadZipFile as error:
        raise SystemMatrixError("The CR workbook is not a readable Excel package.") from error
    return [
        (name, archive.read(name))
        for name in archive.namelist()
        if name.startswith(_EMBEDDED_PREFIX) and name.lower().endswith(_EMBEDDED_SUFFIXES)
    ]


def _is_system_matrix(data: bytes) -> tuple[bool, list[str], list[str]]:
    """(is a System Matrix, matrix sheet names, ECUID sheet names) for one embedded workbook."""
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - an unreadable part is simply not the System Matrix
        return False, [], []
    try:
        names = list(workbook.sheetnames)
    finally:
        workbook.close()
    matrix = [n for n in names if parser.is_matrix_sheet(n)]
    ecuid = [n for n in names if parser.is_ecuid_sheet(n)]
    return bool(matrix and ecuid), matrix, ecuid


def _select_embedded(package: bytes) -> tuple[str, bytes]:
    """The single embedded workbook that is a System Matrix. Never picks one of several candidates arbitrarily."""
    if not _has_attachments_sheet(package):
        raise SystemMatrixError("The CR workbook has no Attachments sheet, so no embedded System Matrix was found.")
    matches = [
        (name, data)
        for name, data in _embedded_candidates(package)
        if _is_system_matrix(data)[0]
    ]
    if not matches:
        raise SystemMatrixError("No embedded System Matrix workbook was found in this CR workbook.")
    if len(matches) > 1:
        raise SystemMatrixError(
            "More than one embedded workbook looks like a System Matrix; the correct one cannot be identified."
        )
    return matches[0]


def read_system_matrix(path: str | Path, candidates: Iterable[str] = (), cr_name: str | None = None) -> SystemMatrixWorkbook:
    """Read the CR workbook at `path` and return its System Matrix. Raises SystemMatrixError with a clear message."""
    source = Path(path)
    package = _plain_package(source, candidates)
    embedded_name, data = _select_embedded(package)
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as error:  # noqa: BLE001
        raise SystemMatrixError("The embedded System Matrix workbook is corrupt and could not be opened.") from error
    try:
        _, matrix_names, ecuid_names = _is_system_matrix(data)
        matrix_grid = SheetGrid.from_openpyxl(workbook[matrix_names[0]])
        ecuid_grid = SheetGrid.from_openpyxl(workbook[ecuid_names[0]])
        variants, items = parser.parse_matrix(matrix_grid)
        ecu_ids = parser.parse_ecuid(ecuid_grid)
        sections = parser.parse_sections(matrix_grid)
        header_metadata, footer_metadata = parser.parse_metadata(matrix_grid, sections)
        resolved = [parser.resolve_section(section, index) for section in sections for index in range(len(variants))]
        _logger.debug(
            "system_matrix.sections workbook=%s sections=%d options=%d variants=%d unresolved=%d multi_selected=%d",
            embedded_name,
            len(sections),
            sum(len(section.options) for section in sections),
            len(variants),
            sum(1 for value in resolved if not value.selected_values),
            sum(1 for value in resolved if len(value.selected_values) > 1),
        )
        warnings: list[str] = []
        if all(item.option is None for item in items):
            warnings.append("Option was not available for this System Matrix structure; the Option column is hidden.")
            _logger.info("system_matrix.option_unavailable workbook=%s", embedded_name)
        return SystemMatrixWorkbook(
            cr_name=cr_name or source.name,
            embedded_name=Path(embedded_name).name,
            variants=variants,
            items=items,
            ecu_ids=ecu_ids,
            warnings=tuple(warnings),
            sections=sections,
            header_metadata=header_metadata,
            footer_metadata=footer_metadata,
        )
    finally:
        workbook.close()
