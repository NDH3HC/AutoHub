"""MasterSheet Save: thread affinity and UI responsiveness during the Verify stage.

Uses the real global QThreadPool (no synchronous stub). Blocking is driven by threading.Event with bounded waits.
"""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from app.core.mastersheet import save_service as S
from app.core.mastersheet import document as D
from app.mastersheet.pages import MasterSheetPage
from app.mastersheet.view_model import MasterSheetViewModel
from tests.test_mastersheet_detection import SIX_SAY

_WAIT_MS = 20_000
_NEW_VALUE = "RESPONSIVENESS-TEST"


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _pump_until(qapp, predicate, timeout_ms: int = _WAIT_MS) -> bool:  # noqa: ANN001
    """Process queued Qt events until predicate() holds or the deadline passes. Never blocks the UI thread."""
    loop = QEventLoop()
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(timeout_ms)
    ticker = QTimer()
    ticker.setInterval(5)
    ticker.timeout.connect(lambda: loop.quit() if predicate() else None)
    ticker.start()
    try:
        loop.exec()
    finally:
        ticker.stop()
        deadline.stop()
    return predicate()


def _copy_sample(tmp_path: Path) -> Path:
    if not SIX_SAY.exists():
        pytest.skip(f"{SIX_SAY.name} is not present")
    target = tmp_path / SIX_SAY.name
    shutil.copyfile(SIX_SAY, target)
    return target


def _open_and_edit(qapp, page: MasterSheetPage, path: Path) -> tuple[int, int]:
    page._pick_open_path = lambda: path
    page._choose_file()
    assert _pump_until(qapp, lambda: not page.is_busy), "open did not finish"
    session = page.view_model.session
    address = next(k for k, s in session.document.cells.items() if s.column_key.endswith("|project name"))
    result = page.view_model.edit(address[0], address[1], _NEW_VALUE)
    assert result.ok and result.changed
    page._render()
    return address


class _ThreadRecorder:
    """Records the thread identity of each protected save operation, by name, at its call site."""

    def __init__(self) -> None:
        self.ui_thread = threading.get_ident()
        self.seen: dict[str, set[int]] = {}

    def wrap(self, name: str, fn):  # noqa: ANN001, ANN201
        def recorded(*args, **kwargs):  # noqa: ANN002, ANN003
            self.seen.setdefault(name, set()).add(threading.get_ident())
            return fn(*args, **kwargs)

        return recorded

    def ran_on_worker(self, name: str) -> bool:
        threads = self.seen.get(name, set())
        return bool(threads) and self.ui_thread not in threads


@pytest.fixture
def recorder(monkeypatch):
    rec = _ThreadRecorder()
    for name in (
        "build_patched_package",
        "verify_candidate",
        "read_master_sheet",
        "fingerprint_bytes",
        "_read_adopted",
        "_cleanup_backup",
    ):
        monkeypatch.setattr(S, name, rec.wrap(name, getattr(S, name)))
    return rec


# Thread affinity: heavy steps run on the worker, UI steps run on the Qt UI thread.

def test_heavy_save_steps_run_on_the_worker_thread(qapp, recorder, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open_and_edit(qapp, page, _copy_sample(tmp_path))
        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)
    finally:
        page.deleteLater()

    for name in ("build_patched_package", "verify_candidate", "read_master_sheet", "fingerprint_bytes", "_read_adopted", "_cleanup_backup"):
        assert recorder.ran_on_worker(name), f"{name} did not run on a worker thread"


def test_mark_saved_and_status_run_on_the_ui_thread(qapp, tmp_path: Path, monkeypatch) -> None:
    ui_thread = threading.get_ident()
    threads: dict[str, set[int]] = {}

    original_mark = D.MasterSheetDocument.mark_saved

    def mark(self, snapshot, saved_values):  # noqa: ANN001, ANN202
        threads.setdefault("mark_saved", set()).add(threading.get_ident())
        return original_mark(self, snapshot, saved_values)

    monkeypatch.setattr(D.MasterSheetDocument, "mark_saved", mark)
    page = MasterSheetPage(MasterSheetViewModel())
    original_report = page._report_save

    def report(result):  # noqa: ANN001, ANN202
        threads.setdefault("report_save", set()).add(threading.get_ident())
        return original_report(result)

    monkeypatch.setattr(page, "_report_save", report)
    try:
        _open_and_edit(qapp, page, _copy_sample(tmp_path))
        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)
    finally:
        page.deleteLater()

    assert threads["mark_saved"] == {ui_thread}
    assert threads["report_save"] == {ui_thread}


# UI responsiveness: block the verifier, keep the UI thread processing, then release and finish.

def test_ui_thread_stays_responsive_while_workbook_is_verified(qapp, tmp_path: Path, monkeypatch) -> None:
    release = threading.Event()
    in_verify = threading.Event()
    real_verify = S.verify_candidate

    def blocked_verify(*args, **kwargs):  # noqa: ANN002, ANN003
        in_verify.set()
        release.wait(_WAIT_MS / 1000)
        return real_verify(*args, **kwargs)

    monkeypatch.setattr(S, "verify_candidate", blocked_verify)
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open_and_edit(qapp, page, _copy_sample(tmp_path))
        page.save_button.click()
        assert _pump_until(qapp, in_verify.is_set), "the verifier never started"

        # The UI thread must still run a timer, a button action, and a queued signal while the worker is blocked.
        ticks: list[int] = []
        QTimer.singleShot(0, lambda: ticks.append(1))
        clicks: list[int] = []
        page.search_box.textChanged.connect(lambda _text: clicks.append(1))
        assert _pump_until(qapp, lambda: bool(ticks)), "the UI thread did not run a timer during verification"
        page.search_box.setText("x")
        assert clicks, "the UI thread did not deliver a queued text signal during verification"
        assert page.is_busy is True
        assert page.save_button.isEnabled() is False

        release.set()
        assert _pump_until(qapp, lambda: not page.is_busy), "save did not complete after release"
        assert page.save_button.isEnabled() is False
        assert page.view_model.dirty_count == 0
    finally:
        release.set()
        page.deleteLater()


def test_save_controls_are_restored_after_a_blocked_save_completes(qapp, tmp_path: Path, monkeypatch) -> None:
    release = threading.Event()
    in_verify = threading.Event()
    real_verify = S.verify_candidate

    def blocked_verify(*args, **kwargs):  # noqa: ANN002, ANN003
        in_verify.set()
        release.wait(_WAIT_MS / 1000)
        return real_verify(*args, **kwargs)

    monkeypatch.setattr(S, "verify_candidate", blocked_verify)
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        _open_and_edit(qapp, page, _copy_sample(tmp_path))
        page.save_button.click()
        assert _pump_until(qapp, in_verify.is_set)
        assert page._progress.isHidden() is False
        assert page._open.isEnabled() is False
        release.set()
        assert _pump_until(qapp, lambda: not page.is_busy)
        assert page._progress.isHidden() is True
        assert page._open.isEnabled() is True
        assert page.save_as_button.isEnabled() is True
    finally:
        release.set()
        page.deleteLater()


def test_stage_text_reaches_verifying_workbook_while_blocked(qapp, tmp_path: Path, monkeypatch) -> None:
    release = threading.Event()
    in_verify = threading.Event()
    real_verify = S.verify_candidate

    def blocked_verify(*args, **kwargs):  # noqa: ANN002, ANN003
        in_verify.set()
        release.wait(_WAIT_MS / 1000)
        return real_verify(*args, **kwargs)

    monkeypatch.setattr(S, "verify_candidate", blocked_verify)
    page = MasterSheetPage(MasterSheetViewModel())
    stages: list[str] = []
    try:
        _open_and_edit(qapp, page, _copy_sample(tmp_path))
        page._runner.stageChanged.connect(stages.append)
        page.save_button.click()
        assert _pump_until(qapp, in_verify.is_set)
        release.set()
        assert _pump_until(qapp, lambda: not page.is_busy)
    finally:
        release.set()
        page.deleteLater()

    assert "Writing MasterSheet..." in stages
    assert "Verifying workbook..." in stages
    assert "Finalizing Save..." in stages
    assert stages.index("Writing MasterSheet...") < stages.index("Verifying workbook...") < stages.index("Finalizing Save...")
