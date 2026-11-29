"""Sequential password attempts for protected workbooks; stops at the first success and never logs a candidate."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar

from app.core.excel.excel_errors import (
    ExcelHandlerError,
    ExcelOperationCancelled,
    WorkbookPasswordRejectedError,
    WorkbookPasswordRequiredError,
)
from app.core.excel.excel_logging import logger

T = TypeVar("T")


def open_with_candidates(
    candidates: Sequence[str],
    opener: Callable[[str], T],
    *,
    operation_path: str | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> T:
    """Try each candidate once, in order, until one opens the workbook.

    `opener` receives one password and either returns a handle or raises. Only a
    WorkbookPasswordRequiredError means "this password was rejected"; any other ExcelHandlerError
    is a real failure and stops the loop immediately. Cancellation is checked before each attempt.
    """
    cancelled = is_cancelled or (lambda: False)
    if not candidates:
        raise WorkbookPasswordRequiredError(
            "This workbook is password protected. Add a password in Settings > Privacy and try again.",
            operation="open",
            path=operation_path,
        )
    attempts = 0
    total = len(candidates)
    for index, candidate in enumerate(candidates, start=1):
        if cancelled():
            raise ExcelOperationCancelled("Operation was cancelled.", operation="open", path=operation_path)
        attempts += 1
        logger.info("Trying configured Excel credential %d of %d.", index, total)
        try:
            handle = opener(candidate)
        except WorkbookPasswordRequiredError:
            continue
        except ExcelHandlerError:
            raise
        logger.info(
            "Protected workbook opened using configured credential index: %d",
            index,
        )
        return handle
    logger.info("Excel workbook password attempts exhausted: %d", attempts)
    raise WorkbookPasswordRejectedError(
        "Unable to open the protected workbook using the configured passwords.",
        operation="open",
        path=operation_path,
    )
