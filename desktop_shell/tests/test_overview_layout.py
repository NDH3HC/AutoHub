"""Test > Overview suite-card grid: column count, equal widths, top-left placement, and Open Suite routing."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QSize
from PySide6.QtWidgets import QApplication

from app.testing import excel_pages
from app.testing.excel_pages import OverviewPage, SuiteCardGrid
from app.testing.suite_card import SuiteCard
from app.testing.suite_registry import SUITES


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _cards(page: OverviewPage) -> list[SuiteCard]:
    return page.findChildren(SuiteCard)


def _grid(page: OverviewPage) -> SuiteCardGrid:
    return page.findChild(SuiteCardGrid)


def _place(qapp, page: OverviewPage, width: int) -> None:
    page.resize(QSize(width, 600))
    page.show()
    qapp.processEvents()


def test_current_suites_are_laid_out_left_aligned_in_one_row(qapp) -> None:
    page = OverviewPage("test", lambda *_: None, lambda _id: None)
    _place(qapp, page, 1200)
    try:
        cards = _cards(page)
        assert len(cards) == len(SUITES) == 2
        grid = _grid(page).layout()
        positions = [grid.getItemPosition(grid.indexOf(card)) for card in cards]
        assert positions == [(0, 0, 1, 1), (0, 1, 1, 1)]
        left = [card.geometry().left() for card in cards]
        assert left == sorted(left)
        assert cards[0].geometry().top() == cards[1].geometry().top()
        assert cards[0].width() == cards[1].width()
    finally:
        page.close()


def test_empty_third_column_is_not_stretched(qapp) -> None:
    page = OverviewPage("test", lambda *_: None, lambda _id: None)
    _place(qapp, page, 1200)
    try:
        first, second = _cards(page)
        # Two cards occupy the first two columns and do not fill the row.
        assert second.geometry().right() < page.width() - 100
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
    page = OverviewPage("test", lambda *_: None, lambda _id: None)
    _place(qapp, page, 320)
    try:
        cards = _cards(page)
        grid = _grid(page).layout()
        rows = [grid.getItemPosition(grid.indexOf(card))[0] for card in cards]
        assert rows == [0, 1]
        assert cards[0].geometry().left() == cards[1].geometry().left()
    finally:
        page.close()


def test_layout_is_rebuilt_only_when_column_count_changes(qapp, monkeypatch) -> None:
    # The window width is the real input; the grid's width is set by the scroll area, so resize the page.
    page = OverviewPage("test", lambda *_: None, lambda _id: None)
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


def test_open_suite_still_routes_the_clicked_card(qapp) -> None:
    opened: list[str] = []
    page = OverviewPage("test", lambda *_: None, opened.append)
    _place(qapp, page, 1200)
    try:
        pptx_card = next(card for card in _cards(page) if card.suite_id == "pptx_handler")
        pptx_card.open_button.click()
        assert opened == ["pptx_handler"]
    finally:
        page.close()


def test_grid_reuses_the_existing_suite_card_component(qapp) -> None:
    page = OverviewPage("test", lambda *_: None, lambda _id: None)
    try:
        assert all(isinstance(card, SuiteCard) for card in _cards(page))
        assert excel_pages.SUITES is SUITES
    finally:
        page.close()
