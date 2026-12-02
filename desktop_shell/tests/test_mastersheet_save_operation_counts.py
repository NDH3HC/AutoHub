"""MasterSheet Save UI commit: operation counts stay proportional to the saved cells, not the whole workbook.

Counts are taken with spies, not wall-clock time. Inflating the document with clean, never-saved cells must not change
how many cells the commit touches or how many times the grid is rebuilt.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from app.core.mastersheet import document as D
from app.core.mastersheet import save_service as S
from app.core.mastersheet.document import MasterSheetDocument
from app.core.mastersheet.reader import read_master_sheet
from app.mastersheet import pages as P
from app.mastersheet.pages import MasterSheetPage
from app.mastersheet.view_model import MasterSheetViewModel
from tests.test_mastersheet_detection import SIX_SAY

_WAIT_MS = 20_000
_NEW_VALUE = "OPCOUNT-TEST"


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _pump_until(qapp, predicate, timeout_ms: int = _WAIT_MS) -> bool:  # noqa: ANN001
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


def _real_document(tmp_path: Path) -> MasterSheetDocument:
    if not SIX_SAY.exists():
        pytest.skip(f"{SIX_SAY.name} is not present")
    tmp_path.mkdir(parents=True, exist_ok=True)
    target = tmp_path / SIX_SAY.name
    shutil.copyfile(SIX_SAY, target)
    return MasterSheetDocument.from_snapshot(read_master_sheet(target))


def _edit_one(document: MasterSheetDocument) -> tuple[int, int]:
    address = next(k for k, s in document.cells.items() if s.column_key.endswith("|project name"))
    assert document.edit(address[0], address[1], _NEW_VALUE).ok
    return address


class _Counter:
    def __init__(self) -> None:
        self.mark_saved_writes = 0
        self.renders = 0


def _spy_mark_saved(monkeypatch, counter: _Counter) -> None:
    original = D.MasterSheetDocument.mark_saved

    def counted(self, snapshot, saved_values):  # noqa: ANN001, ANN202
        counter.mark_saved_writes += len(saved_values)
        return original(self, snapshot, saved_values)

    monkeypatch.setattr(D.MasterSheetDocument, "mark_saved", counted)


def _commit_counts(tmp_path: Path, monkeypatch, qapp) -> tuple[int, int, int]:
    """Run one real Save through the page; return (cells written by mark_saved, full renders, editable cells)."""
    document = _real_document(tmp_path)
    _edit_one(document)
    editable = len(document.cells)
    counter = _Counter()
    _spy_mark_saved(monkeypatch, counter)

    original_render = MasterSheetPage._render

    def counted_render(self):  # noqa: ANN001, ANN202
        counter.renders += 1
        return original_render(self)

    monkeypatch.setattr(MasterSheetPage, "_render", counted_render)

    page = MasterSheetPage(MasterSheetViewModel())
    try:
        page.view_model.attach(S.MasterSheetSession(
            path=tmp_path / SIX_SAY.name,
            document=document,
            package=(tmp_path / SIX_SAY.name).read_bytes(),
            baseline=S.open_session(tmp_path / SIX_SAY.name).baseline,
            expected=frozenset(document.cells),
        ))
        page._render()
        counter.renders = 0
        page._save_clicked()
        assert _pump_until(qapp, lambda: not page.is_busy)
    finally:
        page.deleteLater()
    return counter.mark_saved_writes, counter.renders, editable


def test_commit_writes_only_the_saved_cells(qapp, tmp_path: Path, monkeypatch) -> None:
    writes, _renders, editable = _commit_counts(tmp_path / "commit", monkeypatch, qapp)

    assert editable > 1, "the sample must have more editable cells than the one saved, or the count proves nothing"
    assert writes == 1, "mark_saved must write only the saved cell, not every editable cell"


def test_successful_save_does_not_rebuild_the_grid(qapp, tmp_path: Path, monkeypatch) -> None:
    _writes, renders, _editable = _commit_counts(tmp_path / "rebuild", monkeypatch, qapp)
    assert renders == 0, "a successful Save must refresh only the saved cells, not rebuild the whole grid"


def test_dirty_queries_track_only_the_dirty_cells(tmp_path: Path) -> None:
    document = _real_document(tmp_path)
    assert document.is_dirty is False
    assert document.dirty_count == 0
    assert document.dirty_cells == ()

    _edit_one(document)
    assert document.dirty_count == 1
    assert len(document.dirty_cells) == 1
    assert document.is_dirty is True


def test_mark_saved_writes_only_the_values_it_is_given(tmp_path: Path, monkeypatch) -> None:
    document = _real_document(tmp_path)
    address = _edit_one(document)
    snapshot = read_master_sheet(tmp_path / SIX_SAY.name)
    raw = next(c.raw_value for row in snapshot.model.rows for c in row.cells if (c.row, c.column) == address)
    display = next(c.display_value for row in snapshot.model.rows for c in row.cells if (c.row, c.column) == address)

    updated: list[tuple[int, int]] = []
    original_items = dict.items

    class Recording(dict):
        def items(self):  # noqa: ANN202
            updated.extend(key for key, _value in original_items(self))
            return original_items(self)

    saved_values = Recording({address: (raw, display)})
    document.mark_saved(snapshot, saved_values)

    assert updated == [address], "mark_saved must iterate only the saved values"
    assert document.dirty_count == 0
    assert document.dirty_count == 0
