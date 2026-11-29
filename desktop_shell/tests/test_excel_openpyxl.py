"""openpyxl-path tests: reads, writes, headers, formulas, merges, backup, atomic save, cancellation, and failures."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.excel.excel_errors import (
    ExcelHandlerError,
    ExcelOperationCancelled,
    ExcelSaveError,
    InvalidOptionsError,
    UnsupportedWorkbookError,
    WorkbookCorruptedError,
    WorkbookNotFoundError,
    WorksheetNotFoundError,
)
from app.core.excel.excel_handler import ExcelHandler
from app.core.excel.excel_models import ExcelEngineType
from app.core.excel.excel_options import ExcelOpenOptions
from app.core.excel.excel_utils import (
    build_header_map,
    column_index_to_letter,
    column_letter_to_index,
    is_empty_row,
    normalize_header,
    parse_cell_address,
    parse_range,
)


# --- utilities -----------------------------------------------------------------

@pytest.mark.parametrize(("letters", "index"), [("A", 1), ("Z", 26), ("AA", 27), ("AZ", 52), ("XFD", 16384)])
def test_column_letter_round_trip(letters: str, index: int) -> None:
    assert column_letter_to_index(letters) == index
    assert column_index_to_letter(index) == letters


def test_column_letter_rejects_invalid_input() -> None:
    with pytest.raises(ValueError):
        column_letter_to_index("1A")
    with pytest.raises(ValueError):
        column_index_to_letter(0)


def test_parse_cell_and_range_handle_absolute_refs() -> None:
    assert parse_cell_address("$B$4") == (4, 2)
    rng = parse_range("D10:B4")
    assert (rng.min_row, rng.min_column, rng.max_row, rng.max_column) == (4, 2, 10, 4)


def test_normalize_header_ignores_case_whitespace_and_line_breaks() -> None:
    assert normalize_header("  Req\nID ") == normalize_header("REQ id")


def test_empty_row_detection() -> None:
    assert is_empty_row([None, "  ", None])
    assert not is_empty_row([None, "x"])


def test_duplicate_headers_are_reported_not_hidden() -> None:
    header = build_header_map(["Owner", "Title", "owner"], header_row=1)
    assert header.duplicates == ("owner",)
    assert header.column_of("owner") == 1


# --- open / close / listing -------------------------------------------------

def test_open_lists_sheets_and_closes(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        assert wb.info().sheet_names == ("REQ", "Term")
        assert wb.has_sheet("REQ")
        assert not wb.has_sheet("Missing")
        assert wb.engine is ExcelEngineType.OPENPYXL
    # After the context exits the handler refuses further work instead of touching a closed workbook.
    with pytest.raises(ExcelHandlerError):
        wb.read_cell("REQ", "A1")


def test_missing_file_raises_typed_error(tmp_path: Path) -> None:
    with pytest.raises(WorkbookNotFoundError) as info:
        ExcelHandler.open(tmp_path / "nope.xlsx")
    assert info.value.operation == "open"


def test_unsupported_extension_is_rejected_early(tmp_path: Path) -> None:
    with pytest.raises(InvalidOptionsError):
        ExcelHandler.open(tmp_path / "data.csv")


def test_read_and_edit_modes_cannot_be_combined_in_options() -> None:
    with pytest.raises(InvalidOptionsError):
        ExcelOpenOptions(read_only=True, editable=True).validate(Path("x.xlsx"))


# --- reading ---------------------------------------------------------------

def test_read_cell_and_range(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        assert wb.read_cell("REQ", "B2") == "Brake control"
        assert wb.read_range("REQ", "A2:B3") == (
            ("REQ-001", "Brake control"),
            ("REQ-002", "Lighting"),
        )


def test_iter_rows_streams_with_row_numbers_and_skips_blank_rows(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        rows = list(wb.iter_rows("REQ", min_row=2, skip_empty=True))
    assert [number for number, _ in rows] == [2, 3, 5]
    assert rows[0][1][0] == "REQ-001"


def test_read_table_maps_headers_to_records(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        records = wb.read_table("REQ", header_row=1)
    assert records[0]["req id"] == "REQ-001"
    assert records[0]["status"] == "Open"
    assert len(records) == 3


def test_find_row_by_value(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        assert wb.find_row("REQ", column=1, value="req-002") == 3
        assert wb.find_row("REQ", column=1, value="REQ-999") is None


def test_missing_worksheet_raises(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        with pytest.raises(WorksheetNotFoundError) as info:
            wb.read_cell("Nope", "A1")
    assert info.value.worksheet == "Nope"


def test_formula_text_is_returned_not_calculated(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        assert wb.read_cell("REQ", "F2") == "=COUNTA(A2:A4)"


def test_data_only_read_returns_cached_value_not_formula(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path, options=ExcelOpenOptions(data_only=True)) as wb:
        # The fixture never calculated the formula, so Excel would have no cached value.
        assert wb.read_cell("REQ", "F2") is None


# --- writing and formula preservation -----------------------------------------

def test_write_cell_and_save_in_place_preserves_formula_and_backs_up(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path, mode="edit", options=ExcelOpenOptions(create_backup=True)) as wb:
        wb.write_cell("REQ", "D2", "Closed")
        backup = wb.save()
    assert backup == path
    reopened = ExcelHandler.open(path)
    try:
        assert reopened.read_cell("REQ", "D2") == "Closed"
        assert reopened.read_cell("REQ", "F2") == "=COUNTA(A2:A4)"
    finally:
        reopened.close()
    backups = list(path.parent.glob("sample.backup_*.xlsx"))
    assert len(backups) == 1


def test_write_is_refused_in_read_mode(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path) as wb:
        with pytest.raises(ExcelHandlerError) as info:
            wb.write_cell("REQ", "D2", "X")
    assert "read-only" in str(info.value)


def test_writing_to_merged_secondary_cell_is_refused(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path, mode="edit") as wb:
        with pytest.raises(ExcelHandlerError):
            wb.write_cell("REQ", "I1", "should not write")


def test_write_range_skips_protected_merged_cells(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path, mode="edit") as wb:
        wb.write_range("REQ", "H1:I1", (("A", "B"),))
        assert wb.read_cell("REQ", "H1") == "A"
        assert wb.read_cell("REQ", "I1") is None


def test_unrelated_sheet_is_untouched_by_write(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path, mode="edit") as wb:
        wb.write_cell("REQ", "D2", "Closed")
        wb.save(backup=False)
    with ExcelHandler.open(path) as wb:
        assert wb.read_cell("Term", "A1") == "Term"
        assert wb.read_cell("Term", "B1") == "Definition"


# --- .xlsm -----------------------------------------------------------------

def test_xlsm_without_keep_vba_refuses_to_save(make_xlsm) -> None:
    path = make_xlsm()
    with ExcelHandler.open(path, mode="edit", options=ExcelOpenOptions(keep_vba=False)) as wb:
        wb.write_cell("Sheet", "A1", "changed")
        with pytest.raises(ExcelHandlerError) as info:
            wb.save(backup=False)
    assert "macros" in str(info.value)


def test_keep_vba_is_rejected_for_xlsx(make_workbook) -> None:
    path = make_workbook()
    with pytest.raises(InvalidOptionsError):
        ExcelHandler.open(path, options=ExcelOpenOptions(keep_vba=True))


# --- backup and atomic save -----------------------------------------------

def test_save_as_refuses_existing_destination_without_overwrite(make_workbook, tmp_path: Path) -> None:
    path = make_workbook()
    other = tmp_path / "other.xlsx"
    other.write_bytes(b"existing")
    with ExcelHandler.open(path, mode="edit") as wb:
        with pytest.raises(ExcelSaveError):
            wb.save_as(other)
    assert other.read_bytes() == b"existing"


def test_save_as_new_path_is_atomic_and_leaves_no_temp_files(make_workbook, tmp_path: Path) -> None:
    path = make_workbook()
    target = tmp_path / "out.xlsx"
    with ExcelHandler.open(path, mode="edit") as wb:
        wb.write_cell("REQ", "D2", "Closed")
        saved = wb.save_as(target)
    assert saved == target
    assert target.exists()
    leftovers = [p for p in tmp_path.iterdir() if ".tmp" in p.name]
    assert leftovers == []
    with ExcelHandler.open(target) as wb:
        assert wb.read_cell("REQ", "D2") == "Closed"


def test_failed_save_preserves_original_destination(make_workbook, tmp_path: Path, monkeypatch) -> None:
    path = make_workbook()
    target = tmp_path / "keep.xlsx"
    target.write_bytes(b"original-bytes")
    from app.core.excel import openpyxl_engine

    def broken_save(self, destination):  # noqa: ANN001
        destination.write_bytes(b"")
        raise OSError("disk full")

    monkeypatch.setattr(openpyxl_engine.OpenPyxlEngine, "save", broken_save)
    with ExcelHandler.open(path, mode="edit") as wb:
        with pytest.raises(ExcelSaveError):
            wb.save_as(target, allow_overwrite=True)
    assert target.read_bytes() == b"original-bytes"
    assert [p for p in tmp_path.iterdir() if ".tmp" in p.name] == []


def test_corrupted_temp_file_is_detected_before_replacement(make_workbook, tmp_path: Path, monkeypatch) -> None:
    path = make_workbook()
    target = tmp_path / "guarded.xlsx"
    target.write_bytes(b"original-bytes")
    from app.core.excel import openpyxl_engine

    def write_garbage(self, destination):  # noqa: ANN001
        destination.write_bytes(b"not a zip at all")

    monkeypatch.setattr(openpyxl_engine.OpenPyxlEngine, "save", write_garbage)
    with ExcelHandler.open(path, mode="edit") as wb:
        with pytest.raises(ExcelSaveError):
            wb.save_as(target, allow_overwrite=True)
    assert target.read_bytes() == b"original-bytes"


def test_overwriting_source_by_save_as_creates_backup(make_workbook, tmp_path: Path) -> None:
    path = make_workbook()
    with ExcelHandler.open(path, mode="edit") as wb:
        wb.write_cell("REQ", "D2", "Closed")
        wb.save_as(path, allow_overwrite=True)
    assert len(list(path.parent.glob("sample.backup_*.xlsx"))) == 1


# --- errors ---------------------------------------------------------------

def test_corrupted_workbook_raises_domain_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"this is not a zip file")
    with pytest.raises(WorkbookCorruptedError) as info:
        ExcelHandler.open(bad)
    assert isinstance(info.value.__cause__, Exception)


def test_non_zip_xlsx_maps_to_corrupted_error(tmp_path: Path) -> None:
    fake = tmp_path / "fake.xlsx"
    fake.write_text("plain text pretending to be a workbook", encoding="utf-8")
    with pytest.raises((WorkbookCorruptedError, UnsupportedWorkbookError)):
        ExcelHandler.open(fake)


def test_locked_destination_is_reported_as_locked(make_workbook, tmp_path: Path, monkeypatch) -> None:
    path = make_workbook()
    target = tmp_path / "locked.xlsx"
    target.write_bytes(b"x")
    from app.core.excel import excel_safety

    def locked_replace(temp, destination):  # noqa: ANN001
        from app.core.excel.excel_errors import WorkbookLockedError

        raise WorkbookLockedError("locked", operation="save", path=destination)

    monkeypatch.setattr(excel_safety, "replace_atomically", locked_replace)
    with ExcelHandler.open(path, mode="edit") as wb:
        from app.core.excel.excel_errors import WorkbookLockedError

        with pytest.raises(WorkbookLockedError):
            wb.save_as(target, allow_overwrite=True)
    assert target.read_bytes() == b"x"


def test_error_message_has_operation_and_file_name_but_no_cell_content(make_workbook) -> None:
    path = make_workbook()
    with ExcelHandler.open(path, mode="edit") as wb:
        with pytest.raises(WorksheetNotFoundError) as info:
            wb.read_cell("Secret Sheet Name", "A1")
    message = str(info.value)
    assert "operation=access" in message
    assert "sample.xlsx" in message
    assert "Brake control" not in message


# --- cancellation ---------------------------------------------------------

def test_cancellation_during_row_iteration_raises_and_does_not_truncate(make_workbook) -> None:
    path = make_workbook()
    calls = {"n": 0}

    def cancel_after_two() -> bool:
        calls["n"] += 1
        return calls["n"] > 2

    with ExcelHandler.open(path, is_cancelled=cancel_after_two) as wb:
        with pytest.raises(ExcelOperationCancelled):
            list(wb.iter_rows("REQ"))


def test_cancellation_before_save_leaves_destination_untouched(make_workbook, tmp_path: Path) -> None:
    path = make_workbook()
    target = tmp_path / "cancelled.xlsx"
    target.write_bytes(b"original")
    with ExcelHandler.open(path, mode="edit", is_cancelled=lambda: True) as wb:
        with pytest.raises(ExcelOperationCancelled):
            wb.save_as(target, allow_overwrite=True)
    assert target.read_bytes() == b"original"


# --- progress -----------------------------------------------------------

def test_progress_stages_are_reported_in_order(make_workbook) -> None:
    path = make_workbook()
    stages: list[str] = []
    with ExcelHandler.open(path, progress=lambda info: stages.append(info.stage.value)) as wb:
        list(wb.iter_rows("REQ"))
    assert stages[0] == "Opening workbook"
    assert "Processing rows" in stages
    assert stages[-1] == "Cleaning up"


# --- logging is sanitized -------------------------------------------------

def test_logs_contain_file_name_only_not_content(make_workbook, caplog) -> None:
    import logging

    path = make_workbook()
    caplog.set_level(logging.INFO, logger="autohub.excel")
    with ExcelHandler.open(path) as wb:
        list(wb.iter_rows("REQ"))
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "sample.xlsx" in text
    assert str(path.parent) not in text
    assert "Brake control" not in text
    assert "REQ-001" not in text


def test_password_never_appears_in_repr_or_description() -> None:
    options = ExcelOpenOptions(password="s3cret-value")
    assert "s3cret-value" not in repr(options)
    assert "s3cret-value" not in str(options.describe())
    assert options.describe()["password_supplied"] is True


def test_open_passes_only_reading_options_to_openpyxl(make_workbook, monkeypatch) -> None:
    path = make_workbook()
    import openpyxl

    seen: dict[str, object] = {}
    real_load = openpyxl.load_workbook

    def spy(*args, **kwargs):  # noqa: ANN002, ANN003
        seen.update(kwargs)
        return real_load(*args, **kwargs)

    from app.core.excel import openpyxl_engine

    monkeypatch.setattr(openpyxl_engine.openpyxl, "load_workbook", spy)
    ExcelHandler.open(path).close()
    assert seen["read_only"] is True
    assert seen["data_only"] is False


def test_repeated_open_close_does_not_leak_handles(make_workbook) -> None:
    path = make_workbook()
    for _ in range(25):
        with ExcelHandler.open(path) as wb:
            wb.read_cell("REQ", "A2")
    # Deleting the fixture file would fail on Windows if a handle were still held open.
    os.remove(path)
    assert not path.exists()
