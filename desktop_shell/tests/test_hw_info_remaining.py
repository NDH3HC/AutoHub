"""Regression tests for the remaining HW Info limitations: sheet selection, container errors, email warnings,
identifier quality, and logging.

Synthetic fixtures come from hw_info_fixtures and contain no real content. The sample-backed test needs
ECU_INFO_SAMPLE_PASSWORD and is skipped without it.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from app.core.hw_info import excel_reader as XR
from app.core.hw_info import sheet_classifier as SC
from app.core.hw_info.dataset import build_dataset
from app.core.hw_info.email_parser import read_email_hw_info
from app.core.hw_info.errors import (
    CorruptWorkbookError,
    HwInfoErrorCode,
    PasswordProtectedWorkbookError,
    PASSWORD_PROTECTED_MESSAGE,
    UnsupportedWorkbookError,
)
from app.core.hw_info.excel_reader import read_workbook
from app.core.hw_info.models import HwInfoSourceType
from app.core.hw_info.quality import IdentifierQuality, customer_part_quality
from app.core.hw_info.sheet_classifier import SheetClass
from app.core.ecu_info.grid import SheetGrid
from app.core.office.office_errors import OfficeEncryptionRequired
from tests.hw_info_fixtures import (
    COMPLETE_HTML,
    INCOMPLETE_HTML,
    OLE2_HEADER,
    TAB_TEXT_TABLE,
    build_eml,
    data_rows,
    workbook_bytes,
)

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "HwInfomation"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")
requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample workbooks")


def _grid(rows: list[list[object]]) -> SheetGrid:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    return SheetGrid.from_openpyxl(sheet)


# --- 1. current workbook (real sample) -----------------------------------------------------------


@requires_samples
def test_current_sample_selects_mp1_only_and_excludes_instruction_sheet() -> None:
    path = next(SAMPLES.glob("*62XS_MP1*.xlsx"))
    data = path.read_bytes()
    result = read_workbook(data, source_name=path.name)

    classes = {report.name: report.classification for report in result.sheet_reports}
    assert classes["MP1"] is SheetClass.DATA
    assert classes["MPx Instruction"] is SheetClass.INSTRUCTION
    assert len(result.records) == 6
    assert {record.source_location for record in result.records} == {"MP1"}
    assert not any("more than one sheet" in warning for warning in result.warnings)


# --- 2-5. sheet classification on synthetic workbooks -----------------------------------------


def test_two_genuine_data_sheets_are_both_included_with_provenance() -> None:
    data = workbook_bytes(
        {
            "MP1": data_rows(("37820-AAA-M6", "0261S10A01", "0261B00A01-00")),
            "MP2": data_rows(("37820-BBB-M6", "0261S10A02", "0261B00A02-00")),
        }
    )

    result = read_workbook(data, source_name="two.xlsx")

    assert {record.honda_part_number for record in result.records} == {"37820-AAA-M6", "37820-BBB-M6"}
    assert {record.source_location for record in result.records} == {"MP1", "MP2"}
    assert all(record.source_name == "two.xlsx" for record in result.records)


def test_instruction_sheet_with_pattern_matching_examples_is_excluded() -> None:
    data = workbook_bytes(
        {
            "MP1": data_rows(("37820-AAA-M6", "0261S10A01", "0261B00A01-00")),
            "Instruction": data_rows(("37820-EXM-M6", "0261S99Z99", "0261B99Z99-00")),
        }
    )

    result = read_workbook(data, source_name="example.xlsx")

    assert {record.honda_part_number for record in result.records} == {"37820-AAA-M6"}
    assert any("instruction" in warning.lower() for warning in result.warnings)


def test_sheet_name_alone_does_not_make_a_sheet_valid() -> None:
    data = workbook_bytes({"MP1": [["Notes"], ["Only text here"]]})

    result = read_workbook(data, source_name="empty.xlsx")

    assert result.records == []
    assert result.sheet_reports[0].classification is SheetClass.UNSUPPORTED


def test_structurally_valid_sheet_with_no_matching_values_is_empty_not_data() -> None:
    data = workbook_bytes({"MP1": data_rows(("NOT-A-PART", "x", "y"))})

    result = read_workbook(data, source_name="odd.xlsx")

    assert result.records == []
    assert result.sheet_reports[0].classification is SheetClass.EMPTY


def test_identical_records_on_two_data_sheets_merge_and_keep_provenance() -> None:
    data = workbook_bytes(
        {
            "MP1": data_rows(("37820-AAA-M6", "0261S10A01", "0261B00A01-00")),
            "MP2": data_rows(("37820-AAA-M6", "0261S10A01", "0261B00A01-00")),
        }
    )
    result = read_workbook(data, source_name="dup.xlsx")

    dataset = build_dataset(result.records, source_type=HwInfoSourceType.EXCEL, source_name="dup.xlsx", warnings=[])

    assert len(dataset.records) == 1
    assert dataset.conflicts == ()
    assert "MP1" in (dataset.records[0].source_location or "")
    assert "MP2" in (dataset.records[0].source_location or "")


def test_conflicting_records_are_preserved_and_marked_as_a_conflict() -> None:
    data = workbook_bytes(
        {
            "MP1": data_rows(("37820-AAA-M6", "0261S10A01", "0261B00A01-00")),
            "MP2": data_rows(("37820-AAA-M6", "0261S10A99", "0261B00A01-00")),
        }
    )
    result = read_workbook(data, source_name="conflict.xlsx")

    dataset = build_dataset(result.records, source_type=HwInfoSourceType.EXCEL, source_name="conflict.xlsx", warnings=[])

    assert len(dataset.conflicts) == 1
    assert {record.s_number for record in dataset.records} == {"0261S10A01", "0261S10A99"}


# --- 6-7. container classification --------------------------------------------------------------


def test_password_protected_workbook_is_detected_not_reported_as_corrupt() -> None:
    with pytest.raises(PasswordProtectedWorkbookError) as raised:
        read_workbook(OLE2_HEADER, source_name="locked.xlsx")

    assert raised.value.code is HwInfoErrorCode.PASSWORD_PROTECTED
    assert str(raised.value) == PASSWORD_PROTECTED_MESSAGE


def test_truncated_package_is_reported_as_corrupt_separately_from_encryption() -> None:
    good = workbook_bytes({"MP1": data_rows(("37820-AAA-M6", "0261S10A01", "0261B00A01-00"))})

    with pytest.raises(CorruptWorkbookError) as raised:
        read_workbook(good[: len(good) // 2], source_name="cut.xlsx")

    assert raised.value.code is HwInfoErrorCode.CORRUPT


def test_plain_text_is_reported_as_unsupported_not_corrupt() -> None:
    with pytest.raises(UnsupportedWorkbookError) as raised:
        read_workbook(b"just some text", source_name="notes.xlsx")

    assert raised.value.code is HwInfoErrorCode.UNSUPPORTED


def test_password_protected_file_on_disk_gives_actionable_message(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "locked.xlsx"
    path.write_bytes(OLE2_HEADER)

    def require_password(*_args, **_kwargs):
        raise OfficeEncryptionRequired("no candidate password is configured")

    monkeypatch.setattr(XR.encrypted_office, "decrypt_with_candidates", require_password)

    with pytest.raises(PasswordProtectedWorkbookError) as raised:
        XR.read_excel_hw_info(path, ())

    assert "password-protected" in str(raised.value)


# --- 8. email warnings ---------------------------------------------------------------------------


def test_incomplete_body_with_password_protected_attachment_warns_and_keeps_the_body_row(tmp_path: Path) -> None:
    path = build_eml(
        tmp_path / "locked.eml",
        html=INCOMPLETE_HTML,
        attachments=(("locked.xlsx", OLE2_HEADER),),
    )

    dataset = read_email_hw_info(path, ())

    assert len(dataset.records) == 1
    assert dataset.records[0].s_number is None
    assert any("password-protected" in warning for warning in dataset.warnings)


def test_plain_text_fallback_is_reported_as_a_warning(tmp_path: Path) -> None:
    path = build_eml(tmp_path / "text.eml", text=TAB_TEXT_TABLE)

    dataset = read_email_hw_info(path, ())

    assert len(dataset.records) == 1
    assert any("plain text" in warning for warning in dataset.warnings)


def test_body_gap_is_filled_from_a_matching_attachment_with_its_own_provenance(tmp_path: Path) -> None:
    attachment = workbook_bytes({"MP1": data_rows(("37820-62X -MD10-M6", "0261S10A2Y", "0261B00CE7-00"))})
    path = build_eml(tmp_path / "gap.eml", html=INCOMPLETE_HTML, attachments=(("data.xlsx", attachment),))

    dataset = read_email_hw_info(path, ())

    filled = [record for record in dataset.records if record.s_number == "0261S10A2Y"]
    assert len(filled) == 1
    assert (filled[0].source_location or "").startswith("Attachment data.xlsx")
    assert any("completed from an Excel attachment" in warning for warning in dataset.warnings)


def test_complete_body_is_not_replaced_by_attachment_values(tmp_path: Path) -> None:
    attachment = workbook_bytes({"MP1": data_rows(("37820-62X -MD10-M6", "0261S10ZZZ", "0261B00ZZZ-00"))})
    path = build_eml(tmp_path / "complete.eml", html=COMPLETE_HTML, attachments=(("data.xlsx", attachment),))

    dataset = read_email_hw_info(path, ())

    assert len(dataset.records) == 1
    assert dataset.records[0].s_number == "0261S10A2Y"


def test_email_warnings_contain_no_body_content(tmp_path: Path) -> None:
    secret = "CONFIDENTIAL-BODY-MARKER"
    path = build_eml(tmp_path / "secret.eml", html=INCOMPLETE_HTML.replace("<td></td><td></td>", f"<td>{secret}</td><td></td>", 1))

    dataset = read_email_hw_info(path, ())

    assert all(secret not in warning for warning in dataset.warnings)


# --- 9. truncated identifiers --------------------------------------------------------------------


@pytest.mark.parametrize("value", ["37805-62X-", "37805", "37805-6"])
def test_visibly_truncated_customer_number_is_marked_truncated(value: str) -> None:
    assert customer_part_quality(value) is IdentifierQuality.TRUNCATED


def test_truncated_customer_number_keeps_the_raw_value_and_is_not_completed() -> None:
    grid = _grid(
        [
            ["Customer order number (HW parts number)", "Field 15 Customer part number", "S Number", "B Number"],
            ["37820-62X -MD10-M6", "37805-62X-", "0261S10A2Y", "0261B00CE7-00"],
        ]
    )
    report = SC.classify_sheet("MP1", grid)
    from app.core.hw_info.excel_reader import parse_sheet

    records = parse_sheet(grid, report, source_name="t.xlsx", warnings=[])

    assert len(records) == 1
    assert records[0].customer_part_number == "37805-62X-"
    assert records[0].customer_quality == IdentifierQuality.TRUNCATED.value


def test_truncated_customer_number_is_not_a_confident_join_key() -> None:
    assert customer_part_quality("37805-62X-MD10") is IdentifierQuality.COMPLETE
    assert customer_part_quality("37805-62X-") is IdentifierQuality.TRUNCATED


# --- 10. logging ----------------------------------------------------------------------------------


def test_email_parser_path_does_not_emit_body_text_to_logs(tmp_path: Path, caplog) -> None:
    marker = "SENSITIVE-BODY-TEXT-XYZ"
    path = build_eml(tmp_path / "log.eml", html=INCOMPLETE_HTML.replace("<td></td><td></td>", f"<td>{marker}</td><td></td>", 1))

    with caplog.at_level(logging.DEBUG):
        read_email_hw_info(path, ())

    assert all(marker not in record.getMessage() for record in caplog.records)
