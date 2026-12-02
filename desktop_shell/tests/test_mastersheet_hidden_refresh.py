"""MasterSheet Save: saved cells hidden by search are refreshed correctly when they become visible again.

Uses the real global QThreadPool. Waits are bounded and event-driven, never sleep-based.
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
from app.mastersheet import pages as P
from app.mastersheet.pages import MasterSheetPage
from app.mastersheet.view_model import MasterSheetViewModel
from tests.test_mastersheet_detection import SIX_SAY

_WAIT_MS = 20_000
_NEW_VALUE = "HIDDEN-REFRESH-TEST"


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


def _open_sample(qapp, page: MasterSheetPage, tmp_path: Path) -> tuple[int, int]:
    if not SIX_SAY.exists():
        pytest.skip(f"{SIX_SAY.name} is not present")
    target = tmp_path / SIX_SAY.name
    shutil.copyfile(SIX_SAY, target)
    page._pick_open_path = lambda: target
    page._choose_file()
    assert _pump_until(qapp, lambda: not page.is_busy), "open did not finish"
    session = page.view_model.session
    return next(k for k, s in session.document.cells.items() if s.column_key.endswith("|project name"))


def _table_position(page: MasterSheetPage, address: tuple[int, int]) -> tuple[int, int]:
    return page._table_row_of[address[0]], page._table_col_of[address[1]]


def _item(page: MasterSheetPage, address: tuple[int, int]):
    row, col = _table_position(page, address)
    return page.table.item(row, col)


def _is_dirty_styled(item) -> bool:  # noqa: ANN001
    return item.background().color() == P._DIRTY_BRUSH.color()


def test_saved_cell_hidden_by_search_is_clean_when_shown_again(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        address = _open_sample(qapp, page, tmp_path)
        assert page.view_model.edit(address[0], address[1], _NEW_VALUE).ok
        page._render()
        assert _is_dirty_styled(_item(page, address))

        # Hide the edited row with a search that matches nothing in it.
        page.search_box.setText("no-such-text-anywhere-xyz")
        assert address[0] not in page.visible_row_numbers()

        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)

        assert page.view_model.dirty_count == 0, "the model must be clean after Save"
        assert address[0] not in page.visible_row_numbers(), "the row must stay hidden by the search"
    finally:
        page.deleteLater()


def test_saved_text_and_clean_style_show_when_search_is_cleared(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        address = _open_sample(qapp, page, tmp_path)
        assert page.view_model.edit(address[0], address[1], _NEW_VALUE).ok
        page._render()
        page.search_box.setText("no-such-text-anywhere-xyz")

        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)

        page.search_box.setText("")
        assert address[0] in page.visible_row_numbers()
        item = _item(page, address)
        assert item.text() == _NEW_VALUE, "the visible cell must show the saved text"
        assert not _is_dirty_styled(item), "the saved cell must not keep dirty styling"
        assert item.toolTip() == ""
    finally:
        page.deleteLater()


def test_write_back_coordinate_is_unchanged_after_hidden_save(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        address = _open_sample(qapp, page, tmp_path)
        assert page.view_model.edit(address[0], address[1], _NEW_VALUE).ok
        page._render()
        page.search_box.setText("no-such-text-anywhere-xyz")
        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)

        page.search_box.setText("")
        item = _item(page, address)
        assert item.data(P._ROW_ROLE) == address[0]
        assert item.data(P._COL_ROLE) == address[1]
    finally:
        page.deleteLater()


def test_search_matching_the_saved_value_reveals_the_row_after_save(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        address = _open_sample(qapp, page, tmp_path)
        assert page.view_model.edit(address[0], address[1], _NEW_VALUE).ok
        page._render()
        # The search matches the saved text only after Save, so the row is hidden before Save.
        page.search_box.setText(_NEW_VALUE)
        assert address[0] in page.visible_row_numbers()
        page.search_box.setText("no-such-text-anywhere-xyz")
        assert address[0] not in page.visible_row_numbers()

        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)

        page.search_box.setText(_NEW_VALUE)
        assert address[0] in page.visible_row_numbers()
    finally:
        page.deleteLater()


def test_visibility_follows_the_saved_display_text_without_retyping_the_search(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        address = _open_sample(qapp, page, tmp_path)
        # Padded text: the edit keeps the spaces, the saved display text does not.
        assert page.view_model.edit(address[0], address[1], "  Padded Name  ").ok
        page._render()
        page.search_box.setText("Padded Name")
        assert address[0] in page.visible_row_numbers()

        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)

        session = page.view_model.session
        assert session.document.cells[address].display == "Padded Name"
        expected = page.view_model.matching_rows(page.search_box.text())
        assert expected is not None and address[0] in expected
        assert address[0] in page.visible_row_numbers(), "visibility must match the saved display text"
    finally:
        page.deleteLater()


def test_row_visibility_matches_the_search_right_after_save(qapp, tmp_path: Path) -> None:
    page = MasterSheetPage(MasterSheetViewModel())
    try:
        address = _open_sample(qapp, page, tmp_path)
        assert page.view_model.edit(address[0], address[1], _NEW_VALUE).ok
        page._render()
        page.search_box.setText("no-such-text-anywhere-xyz")

        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)

        # Visibility must agree with the current search without the user editing it again.
        expected = page.view_model.matching_rows(page.search_box.text())
        assert expected is not None
        assert set(page.visible_row_numbers()) == {n for n in page._row_numbers if n in expected}
    finally:
        page.deleteLater()


def test_successful_save_with_hidden_row_does_not_fully_render(qapp, tmp_path: Path, monkeypatch) -> None:
    renders: list[int] = []
    original_render = MasterSheetPage._render

    def counted(self):  # noqa: ANN001, ANN202
        renders.append(1)
        return original_render(self)

    page = MasterSheetPage(MasterSheetViewModel())
    try:
        address = _open_sample(qapp, page, tmp_path)
        assert page.view_model.edit(address[0], address[1], _NEW_VALUE).ok
        page._render()
        page.search_box.setText("no-such-text-anywhere-xyz")
        monkeypatch.setattr(MasterSheetPage, "_render", counted)

        page.save_button.click()
        assert _pump_until(qapp, lambda: not page.is_busy)
    finally:
        page.deleteLater()

    assert renders == [], "a successful Save must not run a full table render"
