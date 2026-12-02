"""Background job runner for Office I/O: one active job per owner, results delivered on the Qt UI thread.

Operations run on the global QThreadPool and never touch widgets. They report stage text and return typed results
or raise typed errors; the runner forwards them through queued Qt signals. A result is delivered only while its job
is still the owner's active job, so a late result from an invalidated job is dropped.
"""

from __future__ import annotations

import itertools
import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from app.core.office.office_errors import OfficeOperationCancelled

logger = logging.getLogger("autohub.office")

_job_ids = itertools.count(1)
_registry_lock = threading.Lock()
_live_jobs: dict[int, OfficeJob] = {}


class OfficeJobFailure(Exception):
    """A user-safe failure raised by an operation. Its message is shown as is."""


class OfficeJobContext:
    """Passed to each operation: stage text for the UI and cooperative cancellation checkpoints."""

    def __init__(self, cancel: threading.Event, report_stage: Callable[[str], None]) -> None:
        self._cancel = cancel
        self._report_stage = report_stage

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    def stage(self, text: str) -> None:
        self._report_stage(text)

    def wait_for_cancel(self, timeout_s: float) -> bool:
        """Block this worker (never the UI thread) until cancel is requested or the timeout passes."""
        return self._cancel.wait(timeout_s)

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise OfficeOperationCancelled("The operation was cancelled.")


@contextmanager
def com_initialized() -> Iterator[None]:
    """Initialize COM on the current worker thread and always uninitialize it. A no-op without pywin32."""
    try:
        import pythoncom
    except ImportError:
        yield
        return
    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


class _JobSignals(QObject):
    stage = Signal(int, str)
    succeeded = Signal(int, object)
    failed = Signal(int, object)
    cancelled = Signal(int)
    ended = Signal(int)


class OfficeJob(QRunnable):
    """One operation on a pool thread. Emits exactly one of succeeded, failed or cancelled, then ended."""

    def __init__(
        self,
        job_id: int,
        operation: Callable[[OfficeJobContext], Any],
        *,
        failure_message: str,
        requires_com: bool,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.job_id = job_id
        self.signals = _JobSignals()
        self._operation = operation
        self._failure_message = failure_message
        self._requires_com = requires_com
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        context = OfficeJobContext(self._cancel, self._emit_stage)
        try:
            result = self._execute(context)
        except OfficeOperationCancelled:
            self.signals.cancelled.emit(self.job_id)
        except Exception as error:  # noqa: BLE001 - every failure reaches the UI as a typed, user-safe value
            self.signals.failed.emit(self.job_id, self._user_failure(error))
        else:
            self.signals.succeeded.emit(self.job_id, result)
        finally:
            self.signals.ended.emit(self.job_id)

    def _execute(self, context: OfficeJobContext) -> Any:
        context.check_cancelled()
        if not self._requires_com:
            return self._operation(context)
        with com_initialized():
            return self._operation(context)

    def _user_failure(self, error: Exception) -> Exception:
        if isinstance(error, OfficeJobFailure):
            return error
        logger.error("office.job_unexpected error=%s", type(error).__name__)
        return OfficeJobFailure(self._failure_message)

    def _emit_stage(self, text: str) -> None:
        self.signals.stage.emit(self.job_id, text)


def _forget_job(job_id: int) -> None:
    with _registry_lock:
        _live_jobs.pop(job_id, None)


class OfficeJobRunner(QObject):
    """Owns at most one active job for one owner. Emits `finished` before the outcome, so the owner can start again."""

    started = Signal(str)
    stageChanged = Signal(str)
    finished = Signal()
    succeeded = Signal(object)
    failed = Signal(object)
    cancelled = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._active: OfficeJob | None = None
        self._last_stage = ""
        if parent is not None:
            # A late result must never reach a page that was destroyed while its job was still running.
            parent.destroyed.connect(lambda *_args: self._detach_on_destroy())

    @property
    def is_busy(self) -> bool:
        return self._active is not None

    def start(
        self,
        operation: Callable[[OfficeJobContext], Any],
        *,
        stage: str,
        failure_message: str,
        requires_com: bool = False,
    ) -> bool:
        """Start one job. Returns False and starts nothing while a job is active (duplicate-click guard)."""
        if self._active is not None:
            return False
        job = OfficeJob(
            next(_job_ids),
            operation,
            failure_message=failure_message,
            requires_com=requires_com,
        )
        with _registry_lock:
            _live_jobs[job.job_id] = job
        job.signals.ended.connect(_forget_job)
        job.signals.stage.connect(self._on_stage)
        job.signals.succeeded.connect(self._on_succeeded)
        job.signals.failed.connect(self._on_failed)
        job.signals.cancelled.connect(self._on_cancelled)
        self._active = job
        self._last_stage = stage
        # Set busy before the pool runs, so an owner sees the state even if the job finishes at once.
        self.started.emit(stage)
        QThreadPool.globalInstance().start(job)
        return True

    def cancel(self) -> None:
        """Request a stop at the next checkpoint. The job still emits `cancelled` when it stops."""
        if self._active is not None:
            self._active.cancel()

    def invalidate(self) -> None:
        """Detach the active job without waiting for it: its later result is dropped and the owner is reset."""
        job = self._active
        if job is None:
            return
        job.cancel()
        self._active = None
        self.finished.emit()

    def _detach_on_destroy(self) -> None:
        # The owner is gone, so only cancel and drop the job; emitting would call into deleted widgets.
        if self._active is not None:
            self._active.cancel()
            self._active = None

    def _is_active(self, job_id: int) -> bool:
        return self._active is not None and self._active.job_id == job_id

    def _complete(self, job_id: int) -> bool:
        if not self._is_active(job_id):
            return False
        self._active = None
        self.finished.emit()
        return True

    def _on_stage(self, job_id: int, text: str) -> None:
        # Stage text is only re-emitted when it changes, so repeated reports do not flood the UI.
        if self._is_active(job_id) and text != self._last_stage:
            self._last_stage = text
            self.stageChanged.emit(text)

    def _on_succeeded(self, job_id: int, result: object) -> None:
        if self._complete(job_id):
            self.succeeded.emit(result)

    def _on_failed(self, job_id: int, error: object) -> None:
        if self._complete(job_id):
            self.failed.emit(error)

    def _on_cancelled(self, job_id: int) -> None:
        if self._complete(job_id):
            self.cancelled.emit()


def cancel_all_office_jobs() -> None:
    """Ask every live job to stop at its next checkpoint."""
    with _registry_lock:
        jobs = tuple(_live_jobs.values())
    for job in jobs:
        job.cancel()


def shutdown_office_jobs(timeout_ms: int) -> bool:
    """Explicit exit policy: cancel at checkpoints, then wait a bounded time. Returns False if a worker is still busy."""
    cancel_all_office_jobs()
    return QThreadPool.globalInstance().waitForDone(timeout_ms)


def live_office_job_count() -> int:
    with _registry_lock:
        return len(_live_jobs)
