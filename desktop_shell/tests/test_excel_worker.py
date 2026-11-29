"""Worker tests: an Excel job runs off the UI thread, reports progress and completion, and honors cancellation."""

from __future__ import annotations

import os
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEventLoop, QThreadPool, QTimer
from PySide6.QtWidgets import QApplication

from app.core.excel.excel_errors import ExcelHandlerError, ExcelOperationCancelled
from app.core.excel.excel_handler import ExcelHandler
from app.core.excel.excel_models import ProgressInfo
from app.core.excel.excel_worker import ExcelJob


@pytest.fixture(scope="module")
def qapp():
    # Create a QApplication (a superset of QCoreApplication) so later GUI tests in the same process can reuse it.
    app = QCoreApplication.instance() or QApplication([])
    yield app


def _wait_for(qapp, predicate, timeout_ms: int = 5000) -> None:
    loop = QEventLoop()
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(timeout_ms)
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if predicate() else None)
    poll.start(10)
    loop.exec()
    poll.stop()
    deadline.stop()


def test_job_reads_workbook_on_worker_thread_and_emits_result(qapp, make_workbook) -> None:
    path = make_workbook()
    results: list[object] = []
    worker_threads: list[int] = []
    main_thread = threading.get_ident()

    def operation(is_cancelled, report):  # noqa: ANN001
        worker_threads.append(threading.get_ident())
        with ExcelHandler.open(path, is_cancelled=is_cancelled, progress=report) as wb:
            return wb.read_cell("REQ", "B2")

    job = ExcelJob(operation)
    job.signals.finished.connect(results.append)
    QThreadPool.globalInstance().start(job)
    _wait_for(qapp, lambda: bool(results))

    assert results == ["Brake control"]
    assert worker_threads and worker_threads[0] != main_thread


def test_progress_is_delivered_to_ui_thread(qapp, make_workbook) -> None:
    path = make_workbook()
    stages: list[ProgressInfo] = []
    done: list[object] = []

    def operation(is_cancelled, report):  # noqa: ANN001
        with ExcelHandler.open(path, is_cancelled=is_cancelled, progress=report) as wb:
            list(wb.iter_rows("REQ"))
        return "ok"

    job = ExcelJob(operation)
    job.signals.progress.connect(stages.append)
    job.signals.finished.connect(done.append)
    QThreadPool.globalInstance().start(job)
    _wait_for(qapp, lambda: bool(done))

    assert done == ["ok"]
    assert any(info.stage.value == "Opening workbook" for info in stages)


def test_cancellation_emits_cancelled_and_not_finished(qapp, make_workbook, tmp_path: Path) -> None:
    path = make_workbook()
    target = tmp_path / "out.xlsx"
    target.write_bytes(b"original")
    cancelled: list[bool] = []
    finished: list[object] = []
    started = threading.Event()

    def operation(is_cancelled, report):  # noqa: ANN001
        started.set()
        with ExcelHandler.open(path, mode="edit", is_cancelled=is_cancelled, progress=report) as wb:
            waited = 0.0
            while not is_cancelled() and waited < 5.0:  # bounded so a missed cancel fails instead of hanging
                threading.Event().wait(0.01)
                waited += 0.01
            wb.save_as(target, allow_overwrite=True)  # must raise ExcelOperationCancelled before writing
        return "should not finish"

    job = ExcelJob(operation)
    job.signals.cancelled.connect(lambda: cancelled.append(True))
    job.signals.finished.connect(finished.append)
    QThreadPool.globalInstance().start(job)
    started.wait(5)
    job.cancel()
    _wait_for(qapp, lambda: bool(cancelled) or bool(finished))

    assert cancelled == [True]
    assert finished == []
    assert target.read_bytes() == b"original"


def test_domain_error_is_reported_as_failed_with_typed_error(qapp, tmp_path: Path) -> None:
    failures: list[object] = []

    def operation(is_cancelled, report):  # noqa: ANN001
        ExcelHandler.open(tmp_path / "missing.xlsx")
        return "unreachable"

    job = ExcelJob(operation)
    job.signals.failed.connect(failures.append)
    QThreadPool.globalInstance().start(job)
    _wait_for(qapp, lambda: bool(failures))

    assert len(failures) == 1
    assert isinstance(failures[0], ExcelHandlerError)


def test_unexpected_exception_is_generic_and_does_not_leak_message(qapp) -> None:
    failures: list[object] = []

    def operation(is_cancelled, report):  # noqa: ANN001
        raise RuntimeError("secret cell value: 4711")

    job = ExcelJob(operation)
    job.signals.failed.connect(failures.append)
    QThreadPool.globalInstance().start(job)
    _wait_for(qapp, lambda: bool(failures))

    assert len(failures) == 1
    assert "4711" not in str(failures[0])
    assert "Unexpected Excel failure" in str(failures[0])


def test_cancelled_error_type_is_distinct() -> None:
    assert issubclass(ExcelOperationCancelled, ExcelHandlerError)
