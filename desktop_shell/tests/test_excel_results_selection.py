"""Results page: each row is bound to its ExcelTestResult, and the detail panel always matches the selected row."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.testing import excel_pages
from app.testing.excel_models import ExcelRunSummary, ExcelTestResult, ExcelTestStatus


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _run(*, tag: str = "", results: tuple[ExcelTestResult, ...] | None = None) -> ExcelRunSummary:
    if results is None:
        results = (
            ExcelTestResult("open", "Open workbook", ExcelTestStatus.PASSED, "com", 0, "Workbook opened successfully."),
            ExcelTestResult(
                "list_sheets",
                "List worksheets",
                ExcelTestStatus.PASSED,
                "com",
                5,
                "3 worksheet(s) listed.",
                {"count": 3, "worksheets": ("READ_ME", "WorkFlow_Detail", "REQ")},
            ),
            ExcelTestResult("info", "Read workbook information", ExcelTestStatus.PASSED, "com", 2, "3 sheet(s); VBA: no."),
            ExcelTestResult(
                "read_range",
                "Read cells/range",
                ExcelTestStatus.PASSED,
                "com",
                1,
                "Range read successfully.",
                {"worksheet": "WorkFlow_Detail", "range": "A1", "rows": 1, "columns": 1, "value": "WorkFlow Information"},
            ),
        )
    return ExcelRunSummary(
        status=ExcelTestStatus.PASSED,
        engine="com",
        workbook_name=f"CR-GDI{tag}.xlsx",
        duration_ms=8,
        passed=len(results),
        failed=0,
        skipped=0,
        results=results,
    )


@pytest.fixture
def page(qapp):
    session = excel_pages.ExcelSession()
    widget = excel_pages.ResultsPage(session)
    widget.show()
    return widget


def _detail(page) -> str:
    return page._details.text()


def _select(page, row: int) -> None:
    page._rows.setCurrentRow(row)


def test_four_results_render_four_rows(page) -> None:
    page.show_summary(_run())
    assert page._rows.count() == 4


def test_first_result_is_selected_and_its_details_are_visible(page) -> None:
    page.show_summary(_run())
    assert page._rows.currentRow() == 0
    assert _detail(page).startswith("Test: Open workbook")
    assert "Message: Workbook opened successfully." in _detail(page)


def test_clicking_list_worksheets_shows_its_sheet_names(page) -> None:
    page.show_summary(_run())
    _select(page, 1)
    detail = _detail(page)
    assert detail.startswith("Test: List worksheets")
    assert "Worksheets:" in detail
    assert "- READ_ME" in detail and "- WorkFlow_Detail" in detail and "- REQ" in detail


def test_clicking_read_cells_range_shows_actual_value(page) -> None:
    page.show_summary(_run())
    _select(page, 3)
    detail = _detail(page)
    assert detail.startswith("Test: Read cells/range")
    assert "Range: A1" in detail
    assert "Value: WorkFlow Information" in detail


def test_keyboard_up_and_down_update_details(qapp, page) -> None:
    page.show_summary(_run())
    page._rows.setFocus()
    QTest.keyClick(page._rows, Qt.Key.Key_Down)
    assert page._rows.currentRow() == 1
    assert _detail(page).startswith("Test: List worksheets")
    QTest.keyClick(page._rows, Qt.Key.Key_Down)
    QTest.keyClick(page._rows, Qt.Key.Key_Up)
    assert _detail(page).startswith("Test: List worksheets")
    QTest.keyClick(page._rows, Qt.Key.Key_Up)
    assert _detail(page).startswith("Test: Open workbook")


def test_session_keeps_latest_results_for_a_rebuilt_page(qapp) -> None:
    session = excel_pages.ExcelSession()
    session.publish(_run())
    first = excel_pages.ResultsPage(session)
    first.show()
    _select(first, 2)
    second = excel_pages.ResultsPage(session)
    second.show()
    assert second._rows.count() == 4
    assert second._rows.currentRow() == 0
    assert _detail(second).startswith("Test: Open workbook")


def test_second_run_replaces_rows_without_duplicates(page) -> None:
    page.show_summary(_run())
    page.show_summary(_run(tag="-second"))
    assert page._rows.count() == 4
    assert page._rows.currentRow() == 0
    assert "CR-GDI-second.xlsx" in page._summary_label.text()
    assert "Workbook: CR-GDI-second.xlsx" in _detail(page)


def test_empty_results_show_no_results_message(page) -> None:
    page.show_summary(_run(results=()))
    assert page._rows.count() == 0
    assert _detail(page) == "No test results yet."


def test_selected_row_and_detail_never_disagree(page) -> None:
    page.show_summary(_run())
    for row, expected in enumerate(("Test: Open workbook", "Test: List worksheets", "Test: Read workbook information", "Test: Read cells/range")):
        _select(page, row)
        assert page._rows.currentItem() is not None
        assert _detail(page).startswith(expected)
        bound = page._rows.item(row).data(Qt.ItemDataRole.UserRole)
        assert bound.name == expected.removeprefix("Test: ")


def test_row_keeps_the_structured_result_it_displays(page) -> None:
    summary = _run()
    page.show_summary(summary)
    assert page._rows.item(1).data(Qt.ItemDataRole.UserRole) is summary.results[1]
