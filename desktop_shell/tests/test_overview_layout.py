"""Test > Overview card grid: column count, equal widths, wrap, and rebuild-on-change."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QSize
from PySide6.QtWidgets import QApplication

from app.testing import excel_pages
from app.testing.excel_pages import OverviewPage, SuiteCardGrid, _NavCard


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _cards(page: OverviewPage) -> list[_NavCard]:
    return _grid(page).findChildren(_NavCard)


def _grid(page: OverviewPage) -> SuiteCardGrid:
    # The Project Data grid is created first, so it is the first grid holding navigation cards.
    return next(grid for grid in page.findChildren(SuiteCardGrid) if grid.findChildren(_NavCard))


def _place(qapp, page: OverviewPage, width: int) -> None:
    page.resize(QSize(width, 600))
    page.show()
    qapp.processEvents()


def test_project_data_cards_are_laid_out_two_per_row_on_a_wide_window(qapp) -> None:
    page = OverviewPage("test", lambda *_: None)
    _place(qapp, page, 1200)
    try:
        cards = _cards(page)
        assert len(cards) == len(excel_pages._PROJECT_DATA_CARDS) == 5
        grid = _grid(page).layout()
        positions = [grid.getItemPosition(grid.indexOf(card))[:2] for card in cards]
        assert positions == [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0)]
        assert cards[0].geometry().top() == cards[1].geometry().top()
        # Column widths are integer-split, so the two cards may differ by one pixel.
        assert abs(cards[0].width() - cards[1].width()) <= 1
    finally:
        page.close()


def test_empty_third_column_is_not_stretched(qapp) -> None:
    page = OverviewPage("test", lambda *_: None)
    _place(qapp, page, 1200)
    try:
        second = _cards(page)[1]
        # Cards stay within the Overview content cap instead of stretching across the page.
        assert second.geometry().right() <= excel_pages._OVERVIEW_MAX_WIDTH
    finally:
        page.close()


def test_column_count_follows_width_and_is_capped_at_three(qapp) -> None:
    grid = SuiteCardGrid([])
    assert grid._column_count(0) == 1
    assert grid._column_count(200) == 1
    assert grid._column_count(600) == 2
    assert grid._column_count(900) == 3
    assert grid._column_count(4000) == 3


def test_cards_wrap_when_the_window_is_narrow(qapp) -> None:
    page = OverviewPage("test", lambda *_: None)
    _place(qapp, page, 320)
    try:
        cards = _cards(page)
        grid = _grid(page).layout()
        rows = [grid.getItemPosition(grid.indexOf(card))[0] for card in cards]
        assert rows == list(range(len(cards)))
        assert len({card.geometry().left() for card in cards}) == 1
    finally:
        page.close()


def test_layout_is_rebuilt_only_when_column_count_changes(qapp, monkeypatch) -> None:
    # The window width is the real input; the grid's width is set by the scroll area, so resize the page.
    page = OverviewPage("test", lambda *_: None)
    _place(qapp, page, 1200)
    try:
        grid_widget = _grid(page)
        calls: list[int] = []
        original = grid_widget._relayout

        def counting(columns: int) -> None:
            calls.append(columns)
            original(columns)

        monkeypatch.setattr(grid_widget, "_relayout", counting)
        for width in (1190, 1180, 1210):  # same column count: no rebuild
            page.resize(QSize(width, 600))
            qapp.processEvents()
        assert calls == []
        page.resize(QSize(320, 600))
        qapp.processEvents()
        # A width drop may pass through intermediate column counts; each rebuild must be a real change, and it must end at 1.
        assert calls and calls[-1] == 1
        assert all(a != b for a, b in zip(calls, calls[1:]))
    finally:
        page.close()


