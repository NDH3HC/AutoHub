"""One ExcelHandler contract, run against both engines: list sheets, read cell, read range, missing sheet.

The openpyxl engine runs on a real workbook. The COM engine runs against a mocked COM workbook with the same
collection shape, so no Excel process is started. Any divergence between the engines fails here.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.excel import com_engine
from app.core.excel.com_engine import _plain
from app.core.excel.excel_errors import WorksheetNotFoundError
from app.core.excel.excel_handler import ExcelHandler
from app.testing.excel_models import ExcelTestParams, ExcelTestStatus
from app.testing.excel_suite import ExcelHandlerTestSuite
from tests.test_excel_com_mocked import FakePythonCom, FakeWin32


@pytest.fixture
def workbook(make_workbook) -> Path:
    return make_workbook()


@pytest.fixture
def mocked_com(monkeypatch):
    state = {"win32": FakeWin32(), "pythoncom": FakePythonCom()}
    monkeypatch.setattr(com_engine, "_import_com", lambda: (state["pythoncom"], state["win32"]))
    return state


@pytest.fixture(params=["openpyxl", "com"])
def handler(request, workbook, mocked_com):
    opened = ExcelHandler.open(workbook, engine=request.param)
    yield opened
    opened.close()


# --- the same contract on both engines ----------------------------------------------------

def test_engine_contract_list_sheets(handler) -> None:
    names = [sheet.name for sheet in handler.list_sheets()]
    assert names == ["REQ", "Term"]


def test_engine_contract_has_sheet(handler) -> None:
    assert handler.has_sheet("REQ") is True
    assert handler.has_sheet("Missing") is False


def test_engine_contract_read_cell(handler) -> None:
    assert handler.read_cell("REQ", "A2") == "REQ-001"


def test_engine_contract_read_range_returns_same_shape(handler) -> None:
    rows = handler.read_range("REQ", "A1:B2")
    assert isinstance(rows, tuple) and all(isinstance(row, tuple) for row in rows)
    assert rows[0] == ("Req ID", "Title")
    assert rows[1] == ("REQ-001", "Brake control")


def test_engine_contract_single_cell_range_keeps_row_shape(handler) -> None:
    assert handler.read_range("REQ", "A2") == (("REQ-001",),)


def test_engine_contract_missing_sheet_raises_typed_error(handler) -> None:
    with pytest.raises(WorksheetNotFoundError):
        handler.read_cell("Missing", "A1")


# --- COM-specific rules ----------------------------------------------------------------

def test_com_read_range_is_one_bulk_read_not_per_cell(mocked_com, workbook) -> None:
    handler = ExcelHandler.open(workbook, engine="com")
    try:
        sheet = handler._engine._workbook.Worksheets("REQ")
        real_range = sheet.Range
        calls = []

        def counting(address):  # noqa: ANN001
            calls.append(address)
            return real_range(address)

        sheet.Range = counting  # type: ignore[method-assign]
        handler.read_range("REQ", "A1:B3")
        assert calls == ["A1:B3"], "a range must be read in a single COM call, not per cell"
    finally:
        handler.close()


def test_com_plain_values_are_never_com_objects() -> None:
    assert _plain(None) is None
    assert _plain("text") == "text"
    assert _plain(3.5) == 3.5
    assert _plain(-2146826281) == "#DIV/0!"
    assert _plain(-2146826246) == "#N/A"


def test_com_session_releases_workbook_and_com_after_reads(mocked_com, workbook) -> None:
    handler = ExcelHandler.open(workbook, engine="com")
    workbook_ref = handler._engine._workbook
    handler.read_cell("REQ", "A1")
    handler.read_range("REQ", "A1:B1")
    handler.close()
    assert handler._engine._workbook is None, "the workbook reference is released"
    assert workbook_ref.closed is True, "the workbook is closed by AutoHub"
    assert mocked_com["pythoncom"].initialized == mocked_com["pythoncom"].uninitialized, "COM init is paired with uninit"


# --- Test module: each test calls its own operation and reports only its own result ---

def _run(path: Path, ids: tuple[str, ...], engine: str = "openpyxl", **params):
    suite = ExcelHandlerTestSuite()
    return suite.run(
        path,
        ids,
        ExcelTestParams(engine=engine, **params),
        progress=lambda _info: None,
        is_cancelled=lambda: False,
    )


def test_suite_list_worksheets_passes_on_openpyxl(workbook) -> None:
    summary = _run(workbook, ("list_sheets",))
    result = summary.results[0]
    assert result.status is ExcelTestStatus.PASSED
    assert "worksheet(s) listed" in result.message


def test_suite_read_range_passes_on_openpyxl_with_metadata_only(workbook) -> None:
    summary = _run(workbook, ("read_range",))
    result = summary.results[0]
    assert result.status is ExcelTestStatus.PASSED
    assert result.message == "Range read successfully."
    assert result.details["range"] == "A1:D5"
    assert "REQ-001" not in result.message


def test_suite_generic_operations_are_not_skipped_on_com(workbook, mocked_com, monkeypatch) -> None:
    from app.testing import excel_suite

    monkeypatch.setattr(excel_suite, "com_available", lambda: True)
    summary = _run(workbook, ("list_sheets", "read_range"), engine="com")
    results = {result.id: result for result in summary.results}
    assert results["list_sheets"].status is ExcelTestStatus.PASSED
    assert results["read_range"].status is ExcelTestStatus.PASSED
    assert all("openpyxl operation" not in result.message for result in summary.results)


def test_suite_results_do_not_reuse_previous_messages(workbook) -> None:
    summary = _run(workbook, ("list_sheets", "read_range", "info"))
    messages = [result.message for result in summary.results]
    assert len(set(messages)) == len(messages), "each result carries its own message"


def test_suite_failure_message_is_the_real_error_not_a_previous_one(workbook) -> None:
    summary = _run(workbook, ("find_headers",), header="Not A Real Header")
    result = summary.results[0]
    assert result.status is ExcelTestStatus.FAILED
    assert 'Header "Not A Real Header" was not found.' == result.message
    assert "openpyxl operation" not in result.message
