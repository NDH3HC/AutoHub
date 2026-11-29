"""Runs one Excel operation on a QThreadPool worker and reports through Qt signals; the core stays Qt-free."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QObject, QRunnable, Signal

from app.core.excel.excel_errors import ExcelHandlerError, ExcelOperationCancelled
from app.core.excel.excel_logging import logger
from app.core.excel.excel_models import ProgressInfo

T = TypeVar("T")


class _Signals(QObject):
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(object)
    cancelled = Signal()


class ExcelJob(QRunnable):
    """A single Excel operation. The callable receives a cancel check and a progress callback."""

    def __init__(
        self,
        operation: Callable[[Callable[[], bool], Callable[[ProgressInfo], None]], T],
    ) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._operation = operation
        self._cancel = threading.Event()
        self.signals = _Signals()

    def cancel(self) -> None:
        """Request cancellation; the worker stops at its next check and emits `cancelled`."""
        self._cancel.set()

    @property
    def is_cancel_requested(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:
        """Runs on a pool thread. The operation owns its workbook session end to end."""
        try:
            result = self._operation(self._cancel.is_set, self._emit_progress)
        except ExcelOperationCancelled:
            self.signals.cancelled.emit()
        except ExcelHandlerError as error:
            self.signals.failed.emit(error)
        except Exception as error:  # noqa: BLE001 - keep the UI message generic; log only the type
            logger.error("excel.job_unexpected error=%s", type(error).__name__)
            self.signals.failed.emit(ExcelHandlerError("Unexpected Excel failure.", operation="job"))
        else:
            self.signals.finished.emit(result)

    def _emit_progress(self, info: ProgressInfo) -> None:
        self.signals.progress.emit(info)


def run_in_pool(pool: Any, job: ExcelJob) -> ExcelJob:
    """Start the job on the given QThreadPool and return it so the caller can connect and cancel."""
    pool.start(job)
    return job
