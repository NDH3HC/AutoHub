"""ExcelHandlerTestSuite behavior: read-only source, write-on-copy, sanitized results, cancellation, cleanup."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.testing import excel_suite
from app.testing.excel_models import ExcelTestParams, ExcelTestStatus
from app.testing.excel_suite import CATALOG, ExcelHandlerTestSuite

READ_IDS = ("open", "list_sheets", "info", "read_range", "find_headers")
WRITE_IDS = ("write_value", "save_as", "atomic_save", "backup")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(suite: ExcelHandlerTestSuite, path: Path, ids: tuple[str, ...], **params):
    return suite.run(
        path,
        ids,
        ExcelTestParams(**params),
        progress=lambda _info: None,
        is_cancelled=lambda: False,
    )


def _by_id(summary):
    return {result.id: result for result in summary.results}


def test_catalog_groups_and_flags_destructive_and_com_tests() -> None:
    by_id = {case.id: case for case in CATALOG}
    assert all(by_id[i].destructive for i in WRITE_IDS)
    assert all(by_id[i].requires_com for i in ("com_connection", "recalculate", "full_rebuild"))
    assert not any(by_id[i].destructive for i in READ_IDS)


def test_read_tests_pass_on_real_workbook(make_workbook) -> None:
    path = make_workbook()
    summary = _run(ExcelHandlerTestSuite(), path, READ_IDS, header="Req ID")
    results = _by_id(summary)
    assert summary.status is ExcelTestStatus.PASSED
    assert all(results[i].status is ExcelTestStatus.PASSED for i in READ_IDS)
    assert summary.workbook_name == path.name
    assert summary.engine == "openpyxl"


def test_find_header_reports_missing_header_as_failed_without_data(make_workbook) -> None:
    path = make_workbook()
    summary = _run(ExcelHandlerTestSuite(), path, ("find_headers",), header="DST No.")
    result = _by_id(summary)["find_headers"]
    assert result.status is ExcelTestStatus.FAILED
    assert "DST No." in result.message
    assert "Brake control" not in result.message


def test_missing_worksheet_is_reported_not_raised(make_workbook) -> None:
    path = make_workbook()
    summary = _run(ExcelHandlerTestSuite(), path, ("read_range",), worksheet="Nope")
    result = _by_id(summary)["read_range"]
    assert result.status is ExcelTestStatus.FAILED
    assert "not found" in result.message


def test_write_tests_never_modify_the_source(make_workbook) -> None:
    path = make_workbook()
    before = _digest(path)
    summary = _run(ExcelHandlerTestSuite(), path, WRITE_IDS, worksheet="REQ")
    assert _digest(path) == before
    assert all(r.status is ExcelTestStatus.PASSED for r in summary.results), [r.message for r in summary.results]


def test_write_test_value_is_verified_on_copy_then_discarded(make_workbook) -> None:
    path = make_workbook()
    summary = _run(ExcelHandlerTestSuite(), path, ("write_value",), worksheet="REQ")
    assert _by_id(summary)["write_value"].status is ExcelTestStatus.PASSED
    assert list(path.parent.glob("*write_*")) == []


def test_temporary_artifacts_are_removed_after_run(make_workbook, monkeypatch) -> None:
    path = make_workbook()
    before = {p.name for p in Path(path.parent).iterdir()}
    created: list[Path] = []
    real_mkdtemp = excel_suite.tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):  # noqa: ANN002, ANN003
        folder = Path(real_mkdtemp(*args, **kwargs))
        created.append(folder)
        return str(folder)

    monkeypatch.setattr(excel_suite.tempfile, "mkdtemp", recording_mkdtemp)
    _run(ExcelHandlerTestSuite(), path, WRITE_IDS, worksheet="REQ")
    assert created, "write tests should have created a temporary folder"
    assert not any(folder.exists() for folder in created), "temporary folder must be deleted after the run"
    assert {p.name for p in Path(path.parent).iterdir()} == before


def test_com_tests_are_skipped_when_pywin32_is_missing(make_workbook, monkeypatch) -> None:
    monkeypatch.setattr(excel_suite, "com_available", lambda: False)
    path = make_workbook()
    summary = _run(ExcelHandlerTestSuite(), path, ("com_connection", "recalculate"))
    results = _by_id(summary)
    assert results["com_connection"].status is ExcelTestStatus.SKIPPED
    assert results["recalculate"].status is ExcelTestStatus.SKIPPED
    assert summary.skipped == 2


def test_cancellation_marks_remaining_tests_cancelled(make_workbook) -> None:
    path = make_workbook()
    calls = {"n": 0}

    def cancel_after_first() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    summary = ExcelHandlerTestSuite().run(
        path,
        READ_IDS,
        ExcelTestParams(),
        progress=lambda _info: None,
        is_cancelled=cancel_after_first,
    )
    assert summary.status is ExcelTestStatus.CANCELLED
    assert any(r.status is ExcelTestStatus.CANCELLED for r in summary.results)


def test_progress_reports_each_test_with_worksheet(make_workbook) -> None:
    path = make_workbook()
    seen: list[str] = []
    ExcelHandlerTestSuite().run(
        path,
        ("open", "list_sheets"),
        ExcelTestParams(worksheet="REQ"),
        progress=lambda info: seen.append(info.message),
        is_cancelled=lambda: False,
    )
    assert any("Open workbook" in message for message in seen)
    assert any("List worksheets" in message for message in seen)


def test_rejects_unsupported_extension(tmp_path: Path) -> None:
    bad = tmp_path / "data.csv"
    bad.write_text("a,b", encoding="utf-8")
    with pytest.raises(Exception) as info:
        ExcelHandlerTestSuite().validate_source(bad)
    assert "xlsx" in str(info.value)


def test_unknown_test_id_is_rejected(make_workbook) -> None:
    with pytest.raises(ValueError):
        _run(ExcelHandlerTestSuite(), make_workbook(), ("does_not_exist",))


def test_worksheet_names_are_reported_once_in_workbook_order(make_workbook) -> None:
    import openpyxl

    path = make_workbook("sheets.xlsx")
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name in ("REQ", "CAL", "Summary"):
        workbook.create_sheet(name)["A1"] = name
    workbook.save(path)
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
    assert _by_id(summary)["read_range"].status is ExcelTestStatus.PASSED


def test_failure_messages_do_not_contain_raw_exception_repr(make_workbook, monkeypatch) -> None:
    path = make_workbook()

    def explode(*args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("secret cell payload 4711")

    monkeypatch.setattr(excel_suite.ExcelHandler, "list_sheets", explode)
    summary = _run(ExcelHandlerTestSuite(), path, ("list_sheets",))
    result = _by_id(summary)["list_sheets"]
    assert result.status is ExcelTestStatus.FAILED
    assert "4711" not in result.message
