"""Suites worksheet selector: one sheet list drives the combo, the run, and the file change."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.testing import excel_pages
from app.testing.excel_models import ExcelTestParams, ExcelTestStatus
from app.testing.excel_suite import ExcelHandlerTestSuite


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


@pytest.fixture
def page(qapp):
    return excel_pages.SuitesPage(excel_pages.ExcelSession())


def _names(page) -> list[str]:
    return [page._worksheet.itemText(index) for index in range(page._worksheet.count())]


_BOOK_COUNTER = {"n": 0}


def _multi_sheet_book(make_workbook, sheets: tuple[str, ...]) -> Path:
    import openpyxl

    # Each call needs its own file: make_workbook() reuses one default name within a test.
    _BOOK_COUNTER["n"] += 1
    path = make_workbook(f"book-{_BOOK_COUNTER['n']}.xlsx")
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name in sheets:
        workbook.create_sheet(name)["A1"] = name
    workbook.save(path)
    return path


def _select_source(page, path: Path) -> None:
    page._source = path
    page._populate_worksheets(path, ())


def test_combo_lists_first_sheet_then_workbook_order(page, make_workbook) -> None:
    path = _multi_sheet_book(make_workbook, ("REQ", "CAL", "COM"))
    _select_source(page, path)
    page._populate_worksheets(path, ("REQ", "CAL", "COM"))
    assert _names(page) == ["(first sheet)", "REQ", "CAL", "COM"]
    assert page._worksheet.currentData() in ("", None)


def test_repopulating_does_not_duplicate_entries(page, make_workbook) -> None:
    path = _multi_sheet_book(make_workbook, ("REQ", "CAL"))
    _select_source(page, path)
    for _ in range(3):
        page._populate_worksheets(path, ("REQ", "CAL"))
    assert _names(page) == ["(first sheet)", "REQ", "CAL"]


def test_surviving_selection_is_kept_across_runs(page, make_workbook) -> None:
    path = _multi_sheet_book(make_workbook, ("REQ", "CAL"))
    _select_source(page, path)
    page._populate_worksheets(path, ("REQ", "CAL"))
    page._worksheet.setCurrentIndex(page._worksheet.findData("CAL"))
    page._populate_worksheets(path, ("REQ", "CAL"))
    assert page._worksheet.currentData() == "CAL"


def test_selection_resets_when_sheet_disappears(page, make_workbook) -> None:
    path = _multi_sheet_book(make_workbook, ("REQ", "CAL"))
    _select_source(page, path)
    page._populate_worksheets(path, ("REQ", "CAL"))
    page._worksheet.setCurrentIndex(page._worksheet.findData("CAL"))
    page._populate_worksheets(path, ("REQ",))
    assert page._worksheet.currentIndex() == 0
    assert _names(page) == ["(first sheet)", "REQ"]


def test_changing_file_clears_old_names_immediately(page, make_workbook) -> None:
    first = _multi_sheet_book(make_workbook, ("REQ", "CAL"))
    second = _multi_sheet_book(make_workbook, ("Only",))
    _select_source(page, first)
    page._populate_worksheets(first, ("REQ", "CAL"))
    _select_source(page, second)
    assert _names(page) == ["(first sheet)"]


def test_late_list_for_previous_file_is_ignored(page, make_workbook) -> None:
    first = _multi_sheet_book(make_workbook, ("REQ", "CAL"))
    second = _multi_sheet_book(make_workbook, ("Only",))
    _select_source(page, second)
    page._populate_worksheets(first, ("REQ", "CAL"))
    assert _names(page) == ["(first sheet)"]


def test_run_emits_worksheet_names_once_and_summary_matches(make_workbook) -> None:
    path = _multi_sheet_book(make_workbook, ("REQ", "CAL", "Summary"))
    seen: list[tuple[str, ...]] = []
    summary = ExcelHandlerTestSuite().run(
        path,
        ("list_sheets", "read_range"),
        ExcelTestParams(engine="openpyxl"),
        progress=lambda _info: None,
        is_cancelled=lambda: False,
        on_worksheets=lambda names: seen.append(tuple(names)),
    )
    assert seen == [("REQ", "CAL", "Summary")]
    assert summary.worksheet_names == ("REQ", "CAL", "Summary")
    read = next(result for result in summary.results if result.id == "read_range")
    assert read.status is ExcelTestStatus.PASSED
    assert read.details["worksheet"] == "REQ"


def test_unexpected_sheet_list_failure_does_not_leak_and_keeps_first_sheet(make_workbook, monkeypatch) -> None:
    from app.testing import excel_suite

    path = _multi_sheet_book(make_workbook, ("REQ",))

    def explode(*args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("secret sheet payload 9001")

    monkeypatch.setattr(excel_suite.ExcelHandler, "list_sheets", explode)
    seen: list[tuple[str, ...]] = []
    summary = ExcelHandlerTestSuite().run(
        path,
        ("list_sheets",),
        ExcelTestParams(engine="openpyxl"),
        progress=lambda _info: None,
        is_cancelled=lambda: False,
        on_worksheets=lambda names: seen.append(tuple(names)),
    )
    assert seen == [()]
    result = summary.results[0]
    assert result.status is ExcelTestStatus.FAILED
    assert "9001" not in result.message
