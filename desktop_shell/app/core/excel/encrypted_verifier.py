"""Decrypts encrypted workbooks in memory with msoffcrypto, and manages the temporary decrypted copy.

The decryption core is shared with PowerPoint (app.core.office.encrypted_office). This module keeps the
Excel-specific messages, log lines, temp naming, and error classes, so Excel behavior does not change.
No Excel is started here, so no password dialog can appear. Passwords are never logged or in exceptions.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from app.core.excel.excel_errors import (
    ExcelOperationCancelled,
    UnsupportedWorkbookError,
    WorkbookPasswordRejectedError,
    WorkbookPasswordRequiredError,
)
from app.core.excel.excel_logging import logger
from app.core.office import encrypted_office
from app.core.office.office_errors import (
    OfficeEncryptionRequired,
    OfficeFileUnreadable,
    OfficeFileUnsupported,
    OfficeOperationCancelled,
    OfficePasswordRejected,
)


def is_encrypted(path: Path) -> bool:
    """Encrypted OOXML files are OLE2 containers; plain workbooks are ZIP packages."""
    return encrypted_office.is_encrypted(path)


def write_temp_workbook(decrypted: bytes, original: Path) -> Path:
    """Write decrypted bytes to a random temp file that keeps the original extension; the caller must remove it."""
    handle, name = tempfile.mkstemp(prefix="autohub_excel_", suffix=original.suffix.lower())
    temp = Path(name)
    try:
        with os.fdopen(handle, "wb") as target:
            target.write(decrypted)
    except BaseException:
        remove_temp_workbook(temp)
        raise
    logger.info("Opening temporary decrypted workbook.")
    return temp


def remove_temp_workbook(temp: Path | None) -> None:
    """Delete the decrypted copy. Never raises: cleanup must not hide the real result."""
    if temp is None:
        return
    try:
        temp.unlink(missing_ok=True)
        logger.info("Temporary decrypted workbook removed.")
    except OSError:
        logger.error("Temporary decrypted workbook could not be removed.")


def decrypt_with_candidates(
    path: Path,
    candidates: tuple[str, ...],
    *,
    is_cancelled: Callable[[], bool] | None = None,
) -> bytes:
    """Decrypt with the first candidate that opens the workbook, in order; returns the plain workbook bytes.

    Raises WorkbookPasswordRequiredError when there are no candidates, and WorkbookPasswordRejectedError when
    none opens the file. Unsupported encrypted containers raise UnsupportedWorkbookError.
    """
    try:
        decrypted = encrypted_office.decrypt_with_candidates(
            path,
            candidates,
            is_cancelled=is_cancelled,
            on_attempt=lambda index, total: logger.info(
                "Trying configured Excel credential %d of %d.", index, total
            ),
            on_rejected=lambda: logger.info("Credential rejected."),
        )
    except OfficeEncryptionRequired as error:
        raise WorkbookPasswordRequiredError(
            "This workbook is password protected. Add a password in Settings > Privacy and try again.",
            operation="open",
            path=path,
        ) from error
    except OfficeFileUnreadable as error:
        raise UnsupportedWorkbookError("Workbook file could not be read.", operation="open", path=path) from error
    except OfficeOperationCancelled as error:
        raise ExcelOperationCancelled("Operation was cancelled.", operation="open", path=path) from error
    except OfficeFileUnsupported as error:
        raise UnsupportedWorkbookError(
            "Encrypted workbook could not be read. The file may be damaged or in an unsupported format.",
            operation="open",
            path=path,
        ) from error
    except OfficePasswordRejected as error:
        raise WorkbookPasswordRejectedError(
            "Unable to open the protected workbook using the configured passwords.",
            operation="open",
            path=path,
        ) from error
    logger.info("Workbook decrypted successfully.")
    return decrypted
