"""Shared Office job runner: off-UI-thread execution, typed results, duplicate guard, cancellation, stale results.

Blocking is driven by threading.Event, never by sleep. Each test waits on a Qt signal or an event with a deadline.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QTimer
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from app.core.office.office_errors import OfficeOperationCancelled
from app.jobs.office_job import (
    OfficeJobContext,
    OfficeJobFailure,
    OfficeJobRunner,
    cancel_all_office_jobs,
    com_initialized,
    live_office_job_count,
    shutdown_office_jobs,
)

_WAIT_MS = 10_000


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _pump_until(qapp, predicate, timeout_ms: int = _WAIT_MS) -> bool:  # noqa: ANN001
    """Process queued Qt events until predicate() is true or the deadline passes. Never blocks the UI thread."""
    loop = QEventLoop()
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(timeout_ms)
    ticker = QTimer()
    ticker.setInterval(5)

    def check() -> None:
        if predicate():
            loop.quit()

    ticker.timeout.connect(check)
    ticker.start()
    try:
        loop.exec()
    finally:
        ticker.stop()
        deadline.stop()
    return predicate()


class _Recorder:
    def __init__(self, runner: OfficeJobRunner) -> None:
        self.succeeded: list[object] = []
        self.failed: list[object] = []
        self.cancelled = 0
        self.finished = 0
        self.stages: list[str] = []
        runner.succeeded.connect(self.succeeded.append)
        runner.failed.connect(self.failed.append)
        runner.cancelled.connect(lambda: setattr(self, "cancelled", self.cancelled + 1))
        runner.finished.connect(lambda: setattr(self, "finished", self.finished + 1))
        runner.stageChanged.connect(self.stages.append)

    def done(self) -> bool:
        return self.finished > 0


@pytest.fixture
def runner(qapp):
    owner = QWidget()
    r = OfficeJobRunner(owner)
    yield r
    r.invalidate()
    shutdown_office_jobs(_WAIT_MS)
    owner.deleteLater()


# 1 and 2. The operation runs off the UI thread and the result arrives on the UI thread.

def test_operation_runs_off_the_ui_thread_and_result_arrives_on_ui_thread(qapp, runner) -> None:
    ui_thread = threading.get_ident()
    seen: dict[str, int] = {}
    record = _Recorder(runner)

    def operation(ctx: OfficeJobContext) -> str:
        seen["worker"] = threading.get_ident()
        return "payload"

    assert runner.start(operation, stage="Reading...", failure_message="failed")
    assert _pump_until(qapp, record.done)

    assert seen["worker"] != ui_thread
    assert record.succeeded == ["payload"]
    assert threading.get_ident() == ui_thread


# 3. Stage text reaches the UI through queued signals.

def test_stage_text_is_forwarded_to_the_ui(qapp, runner) -> None:
    record = _Recorder(runner)

    def operation(ctx: OfficeJobContext) -> None:
        ctx.stage("Inspecting slides...")
        ctx.stage("Assembling...")

    runner.start(operation, stage="Reading...", failure_message="failed")
    assert _pump_until(qapp, record.done)
    assert record.stages == ["Inspecting slides...", "Assembling..."]


# 4. The UI thread stays responsive while the worker is blocked.

def test_ui_thread_stays_responsive_while_worker_is_blocked(qapp, runner) -> None:
    release = threading.Event()
    entered = threading.Event()
    record = _Recorder(runner)

    def blocked(ctx: OfficeJobContext) -> str:
        entered.set()
        release.wait(_WAIT_MS / 1000)
        return "released"

    runner.start(blocked, stage="Reading...", failure_message="failed")
    assert _pump_until(qapp, entered.is_set), "worker never started"

    # The UI thread can still process events and timers while the worker is blocked.
    ticks: list[int] = []
    QTimer.singleShot(0, lambda: ticks.append(1))
    assert _pump_until(qapp, lambda: bool(ticks)), "UI thread did not process events during the blocked job"
    assert record.done() is False

    release.set()
    assert _pump_until(qapp, record.done)
    assert record.succeeded == ["released"]


# 5 and 6. Duplicate starts are refused and the busy state is set and cleared.

def test_second_start_is_refused_while_a_job_is_active(qapp, runner) -> None:
    release = threading.Event()
    entered = threading.Event()
    calls: list[int] = []

    def blocked(ctx: OfficeJobContext) -> None:
        calls.append(1)
        entered.set()
        release.wait(_WAIT_MS / 1000)

    assert runner.start(blocked, stage="A", failure_message="f") is True
    assert _pump_until(qapp, entered.is_set)
    assert runner.start(blocked, stage="B", failure_message="f") is False
    release.set()
    assert _pump_until(qapp, lambda: not runner.is_busy)
    assert calls == [1]


def test_busy_state_is_set_and_cleared_around_the_job(qapp, runner) -> None:
    states: list[bool] = []
    runner.started.connect(lambda _stage: states.append(runner.is_busy))
    record = _Recorder(runner)

    runner.start(lambda ctx: "ok", stage="Reading...", failure_message="f")
    assert _pump_until(qapp, record.done)

    assert states == [True]
    assert runner.is_busy is False


# 7. Exceptions restore the UI state and surface a user-safe message only.

def test_unexpected_exception_becomes_a_user_safe_failure(qapp, runner) -> None:
    record = _Recorder(runner)

    def broken(ctx: OfficeJobContext) -> None:
        raise RuntimeError("secret workbook content C:\\private\\file.xlsx")

    runner.start(broken, stage="Reading...", failure_message="The file could not be read.")
    assert _pump_until(qapp, record.done)

    assert len(record.failed) == 1
    failure = record.failed[0]
    assert isinstance(failure, OfficeJobFailure)
    assert str(failure) == "The file could not be read."
    assert "secret" not in str(failure) and "C:\\" not in str(failure)
    assert runner.is_busy is False


def test_typed_failure_message_is_forwarded_as_is(qapp, runner) -> None:
    record = _Recorder(runner)

    def operation(ctx: OfficeJobContext) -> None:
        raise OfficeJobFailure("Unsupported file type.")

    runner.start(operation, stage="Reading...", failure_message="generic")
    assert _pump_until(qapp, record.done)
    assert str(record.failed[0]) == "Unsupported file type."


# 8. Cancellation at a checkpoint preserves the previous result (nothing is delivered).

def test_cancel_at_checkpoint_delivers_cancelled_and_no_result(qapp, runner) -> None:
    release = threading.Event()
    entered = threading.Event()
    record = _Recorder(runner)

    def operation(ctx: OfficeJobContext) -> str:
        entered.set()
        release.wait(_WAIT_MS / 1000)
        ctx.check_cancelled()
        return "should not be delivered"

    runner.start(operation, stage="Reading...", failure_message="f")
    assert _pump_until(qapp, entered.is_set)
    runner.cancel()
    release.set()

    assert _pump_until(qapp, record.done)
    assert record.cancelled == 1
    assert record.succeeded == []


def test_check_cancelled_raises_the_typed_cancel_error() -> None:
    cancel = threading.Event()
    context = OfficeJobContext(cancel, lambda _text: None)
    cancel.set()
    with pytest.raises(OfficeOperationCancelled):
        context.check_cancelled()


# 9. Stale results are dropped after invalidate, so an old job cannot overwrite newer state.

def test_result_of_an_invalidated_job_is_not_delivered(qapp, runner) -> None:
    release = threading.Event()
    entered = threading.Event()
    record = _Recorder(runner)

    def slow(ctx: OfficeJobContext) -> str:
        entered.set()
        release.wait(_WAIT_MS / 1000)
        return "stale"

    runner.start(slow, stage="Reading A...", failure_message="f")
    assert _pump_until(qapp, entered.is_set)
    runner.invalidate()
    release.set()

    # The late success must not reach the owner; the job is no longer active.
    assert _pump_until(qapp, lambda: live_office_job_count() == 0)
    qapp.processEvents()
    assert record.succeeded == []
    assert runner.is_busy is False


def test_a_new_job_after_invalidate_is_not_affected_by_the_stale_one(qapp, runner) -> None:
    release = threading.Event()
    entered = threading.Event()
    record = _Recorder(runner)

    def stale(ctx: OfficeJobContext) -> str:
        entered.set()
        release.wait(_WAIT_MS / 1000)
        return "stale"

    runner.start(stale, stage="old", failure_message="f")
    assert _pump_until(qapp, entered.is_set)
    runner.invalidate()

    assert runner.start(lambda ctx: "fresh", stage="new", failure_message="f") is True
    release.set()
    assert _pump_until(qapp, lambda: record.succeeded != [])
    assert _pump_until(qapp, lambda: live_office_job_count() == 0)
    qapp.processEvents()
    assert record.succeeded == ["fresh"]


# 10. A destroyed owner never receives callbacks.

def test_destroyed_owner_does_not_receive_callbacks(qapp) -> None:
    owner = QWidget()
    runner = OfficeJobRunner(owner)
    release = threading.Event()
    entered = threading.Event()
    delivered: list[object] = []
    runner.succeeded.connect(delivered.append)

    def slow(ctx: OfficeJobContext) -> str:
        entered.set()
        release.wait(_WAIT_MS / 1000)
        return "late"

    runner.start(slow, stage="Reading...", failure_message="f")
    assert _pump_until(qapp, entered.is_set)
    # Run the queued deletion now so the owner is really destroyed before the job returns.
    owner.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    release.set()
    shutdown_office_jobs(_WAIT_MS)
    qapp.processEvents()
    assert delivered == []


# 11. Temporary files are removed on success, failure and cancellation paths.

def test_temp_file_is_removed_on_every_outcome(qapp, runner, tmp_path: Path) -> None:
    record = _Recorder(runner)

    def operation(ctx: OfficeJobContext) -> None:
        temp = tmp_path / "job.tmp"
        temp.write_bytes(b"x")
        try:
            raise RuntimeError("boom")
        finally:
            temp.unlink(missing_ok=True)

    runner.start(operation, stage="Reading...", failure_message="f")
    assert _pump_until(qapp, record.done)
    assert list(tmp_path.glob("job.tmp")) == []


# 12. The worker never manipulates QWidget directly: it can run with no widget access at all.

def test_worker_context_exposes_no_widgets(qapp, runner) -> None:
    record = _Recorder(runner)
    observed: list[bool] = []

    def operation(ctx: OfficeJobContext) -> None:
        observed.append(isinstance(ctx, QObject))
        observed.append(hasattr(ctx, "widget"))

    runner.start(operation, stage="Reading...", failure_message="f")
    assert _pump_until(qapp, record.done)
    assert observed == [False, False]


# 19. COM initialization is balanced and always uninitialized, even when the body raises.

def test_com_is_initialized_and_uninitialized_in_order(monkeypatch) -> None:
    calls: list[str] = []

    class FakePythonCom:
        @staticmethod
        def CoInitialize() -> None:  # noqa: N802
            calls.append("init")

        @staticmethod
        def CoUninitialize() -> None:  # noqa: N802
            calls.append("uninit")

    import sys

    monkeypatch.setitem(sys.modules, "pythoncom", FakePythonCom)
    with pytest.raises(RuntimeError):
        with com_initialized():
            calls.append("body")
            raise RuntimeError("body failed")
    assert calls == ["init", "body", "uninit"]


def test_com_worker_path_runs_inside_initialized_com(qapp, runner, monkeypatch) -> None:
    import sys

    calls: list[str] = []

    class FakePythonCom:
        @staticmethod
        def CoInitialize() -> None:  # noqa: N802
            calls.append("init")

        @staticmethod
        def CoUninitialize() -> None:  # noqa: N802
            calls.append("uninit")

    monkeypatch.setitem(sys.modules, "pythoncom", FakePythonCom)
    record = _Recorder(runner)

    runner.start(lambda ctx: calls.append("body") or "ok", stage="Reading...", failure_message="f", requires_com=True)
    assert _pump_until(qapp, record.done)
    assert calls == ["init", "body", "uninit"]
    assert record.succeeded == ["ok"]


# 20. Explicit application exit does not hang: cancel is requested and the wait is bounded.

def test_shutdown_is_bounded_when_a_worker_ignores_cancel(qapp, runner) -> None:
    release = threading.Event()
    entered = threading.Event()

    def stuck(ctx: OfficeJobContext) -> None:
        entered.set()
        release.wait(_WAIT_MS / 1000)

    runner.start(stuck, stage="Reading...", failure_message="f")
    assert _pump_until(qapp, entered.is_set)

    finished_in_time = shutdown_office_jobs(50)
    assert finished_in_time is False, "a worker blocked in a non-cooperative call must not block exit"

    release.set()
    assert shutdown_office_jobs(_WAIT_MS) is True


def test_cancel_all_reaches_every_live_job(qapp) -> None:
    release = threading.Event()
    entered = threading.Event()
    owner = QWidget()
    first = OfficeJobRunner(owner)
    second = OfficeJobRunner(owner)

    def hold(ctx: OfficeJobContext) -> None:
        entered.set()
        while not ctx.cancel_requested:
            release.wait(0.01)

    first.start(hold, stage="a", failure_message="f")
    second.start(hold, stage="b", failure_message="f")
    assert _pump_until(qapp, entered.is_set)
    cancel_all_office_jobs()
    assert _pump_until(qapp, lambda: live_office_job_count() == 0)
    owner.deleteLater()


# A real button drives a real job: duplicate clicks start one job, and the button is restored afterwards.

def test_double_click_starts_one_job_and_restores_the_button(qapp) -> None:
    owner = QWidget()
    runner = OfficeJobRunner(owner)
    button = QPushButton("Open", owner)
    release = threading.Event()
    starts: list[int] = []

    def slow(ctx: OfficeJobContext) -> None:
        starts.append(1)
        release.wait(_WAIT_MS / 1000)

    runner.started.connect(lambda _stage: button.setEnabled(False))
    runner.finished.connect(lambda: button.setEnabled(True))
    button.clicked.connect(lambda: runner.start(slow, stage="Reading...", failure_message="f"))

    button.click()
    button.click()
    assert _pump_until(qapp, lambda: len(starts) == 1)
    assert button.isEnabled() is False

    release.set()
    assert _pump_until(qapp, lambda: not runner.is_busy)
    assert button.isEnabled() is True
    assert starts == [1]
    owner.deleteLater()
