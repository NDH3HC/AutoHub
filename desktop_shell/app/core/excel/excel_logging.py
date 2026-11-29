"""Sanitized Excel logging: operation, engine, reason, timing, and counts only; never cell content or secrets."""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.excel.excel_errors import ExcelOperationCancelled

logger = logging.getLogger("autohub.excel")


def safe_file_name(path: Path | str | None) -> str:
    """Only the file name is logged, never the full folder path."""
    if path is None:
        return "<none>"
    return Path(path).name


@contextmanager
def logged_operation(operation: str, path: Path, engine: str) -> Iterator[dict[str, object]]:
    """Log start, success, cancellation, or failure with duration. Yields a dict the caller can enrich."""
    context: dict[str, object] = {}
    started = time.perf_counter()
    logger.info("excel.start operation=%s engine=%s file=%s", operation, engine, safe_file_name(path))
    try:
        yield context
    except ExcelOperationCancelled:
        logger.warning(
            "excel.cancelled operation=%s engine=%s file=%s duration=%.3fs",
            operation,
            engine,
            safe_file_name(path),
            time.perf_counter() - started,
        )
        raise
    except Exception as error:
        logger.error(
            "excel.failed operation=%s engine=%s file=%s error=%s duration=%.3fs",
            operation,
            engine,
            safe_file_name(path),
            type(error).__name__,
            time.perf_counter() - started,
        )
        raise
    else:
        extra = " ".join(f"{key}={value}" for key, value in context.items())
        logger.info(
            "excel.done operation=%s engine=%s file=%s duration=%.3fs %s",
            operation,
            engine,
            safe_file_name(path),
            time.perf_counter() - started,
            extra,
        )
