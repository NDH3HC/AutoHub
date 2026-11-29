"""Read cells/range results: scalar value for one cell, bounded preview for a range, selected sheet honored."""

from __future__ import annotations

import datetime
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import openpyxl
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.core.excel import com_engine
from app.testing import excel_pages
from app.testing.excel_models import ExcelTestParams, ExcelTestStatus
from app.testing.excel_suite import ExcelHandlerTestSuite, _display_value


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


@pytest.fixture
def value_book(tmp_path: Path) -> Path:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    req = workbook.create_sheet("REQ")
    req["A1"], req["B1"], req["C1"] = "DST No.", "Requirement", "Status"
    req["A2"], req["B2"], req["C2"] = 1, 2.5, True
    req["A3"] = datetime.datetime(2026, 11, 11, 9, 30)
    detail = workbook.create_sheet("WorkFlow_Detail")
    detail["A1"] = "WorkFlow Information"
    path = tmp_path / "values.xlsx"
    workbook.save(path)
    return path


def _read(path: Path, sheet: str, address: str):
    summary = ExcelHandlerTestSuite().run(
        path,
        ("read_range",),
        ExcelTestParams(engine="openpyxl", worksheet=sheet, cell_range=address),
        progress=lambda _info: None,
        is_cancelled=lambda: False,
    )
    return summary.results[0]


def test_single_cell_returns_scalar_value_not_nested_list(value_book) -> None:
    result = _read(value_book, "WorkFlow_Detail", "A1")
    assert result.status is ExcelTestStatus.PASSED
    assert result.details["value"] == "WorkFlow Information"
    assert "values_preview" not in result.details


def test_selected_sheet_is_used_not_the_first_one(value_book) -> None:
    assert _read(value_book, "REQ", "A1").details["value"] == "DST No."
    assert _read(value_book, "WorkFlow_Detail", "A1").details["value"] == "WorkFlow Information"


def test_empty_worksheet_selection_uses_first_real_sheet(value_book) -> None:
    result = _read(value_book, "", "A1")
    assert result.details["worksheet"] == "REQ"
    assert result.details["value"] == "DST No."


def test_multi_cell_range_gives_bounded_addressed_preview(value_book) -> None:
    result = _read(value_book, "REQ", "A1:C3")
    preview = dict(result.details["values_preview"])
    assert preview["A1"] == "DST No."
    assert preview["B2"] == 2.5
    assert preview["C2"] is True
    assert preview["A3"] == "2026-11-11 09:30:00"
    assert result.details["preview_total"] == 9
    assert result.details["preview_limited"] is False
    assert "value" not in result.details


def test_large_range_preview_is_limited_but_handler_returns_all(tmp_path: Path) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Big"
    for row in range(1, 11):
        for column in range(1, 6):
            sheet.cell(row=row, column=column, value=row * 10 + column)
    path = tmp_path / "big.xlsx"
    workbook.save(path)
    result = _read(path, "Big", "A1:E10")
    assert len(result.details["values_preview"]) == 20
    assert result.details["preview_total"] == 50
    assert result.details["preview_limited"] is True
    assert result.details["cells_returned"] == 50


def test_display_value_is_plain_and_never_an_object() -> None:
    assert _display_value(None) is None
    assert _display_value(123.45) == 123.45
    assert _display_value(True) is True
    assert _display_value(datetime.date(2026, 11, 11)) == "2026-11-11"
    assert "object at" not in str(_display_value(object()))


def test_results_shows_value_line_for_single_cell(qapp, value_book) -> None:
    result = _read(value_book, "WorkFlow_Detail", "A1")
    lines = excel_pages._details_lines_for(result, "values.xlsx")
    assert "Value: WorkFlow Information" in lines
    assert not any("[[" in line for line in lines)


def test_results_shows_bounded_values_block_for_range(qapp, value_book) -> None:
    result = _read(value_book, "REQ", "A1:C3")
    lines = excel_pages._details_lines_for(result, "values.xlsx")
    assert "Values:" in lines
    assert "A1: DST No." in lines
    assert "C2: True" in lines
    assert not any(line.startswith("Value:") for line in lines)


def test_empty_cell_renders_as_empty_marker() -> None:
    assert excel_pages._format_value(None) == "<empty>"
    assert excel_pages._format_value("") == "<empty>"


def test_combo_is_enabled_after_sheets_load_and_disabled_only_while_running(qapp, value_book) -> None:
    page = excel_pages.SuitesPage(excel_pages.ExcelSession())
    page._source = value_book
    page._populate_worksheets(value_book, ("REQ", "WorkFlow_Detail"))
    page._refresh()
    assert page._worksheet.isEnabled()
    assert [page._worksheet.itemText(i) for i in range(page._worksheet.count())] == [
        "(first sheet)",
        "REQ",
        "WorkFlow_Detail",
    ]


def test_combo_stays_enabled_after_a_failed_sheet_read(qapp, value_book) -> None:
    page = excel_pages.SuitesPage(excel_pages.ExcelSession())
    page._source = value_book
    page._sheet_job = object()
    page._on_sheets_done(value_book, ())
    assert page._sheet_job is None
    assert page._worksheet.isEnabled()
    assert page._worksheet.count() == 1


@pytest.fixture
def com_fake(monkeypatch):
    from tests.test_excel_com_mocked import FakePythonCom, FakeWin32

    win32 = FakeWin32()
    monkeypatch.setattr(com_engine, "_import_com", lambda: (FakePythonCom(), win32))
    return win32


@pytest.fixture
def com_workbook(tmp_path: Path) -> Path:
    from tests.test_excel_com_mocked import _minimal_xlsx

    path = tmp_path / "book.xlsx"
    path.write_bytes(_minimal_xlsx())
    return path


def test_com_read_gives_same_scalar_and_preview_shape(com_fake, com_workbook) -> None:
    single = _read_on(com_workbook, "REQ", "A2")
    assert single.engine == "com"
    assert single.details["value"] == "REQ-001"
    assert "values_preview" not in single.details

    block = _read_on(com_workbook, "REQ", "A1:B2")
    assert dict(block.details["values_preview"])["B2"] == "Brake control"
    assert block.details["preview_total"] == 4


def _read_on(path: Path, sheet: str, address: str):
    summary = ExcelHandlerTestSuite().run(
        path,
        ("read_range",),
        ExcelTestParams(engine="com", worksheet=sheet, cell_range=address),
        progress=lambda _info: None,
        is_cancelled=lambda: False,
    )
    return summary.results[0]
