"""HW Info source tests: Excel and email parsing, attachment fallback, and malformed or unsupported input.

Real-sample tests read the workbooks and emails from data/samples/HwInfomation and need ECU_INFO_SAMPLE_PASSWORD
for the protected workbooks. Nothing from those files is copied into the repository, and nothing is printed.
Malformed-input tests use small in-memory fixtures with no personal data.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

import openpyxl
import pytest

from app.core.hw_info.email_parser import parse_html_tables, parse_plain_text_table, read_email_hw_info
from app.core.hw_info.errors import PASSWORD_PROTECTED_MESSAGE, HwInfoErrorCode, HwInfoReadError
from app.core.hw_info.excel_reader import read_excel_bytes, read_excel_hw_info
from app.core.hw_info.models import HwInfoSourceType

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "HwInfomation"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")
requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample sources")
_CANDIDATES = (PASSWORD,) if PASSWORD else ()


def _sample(name_fragment: str, suffix: str) -> Path:
    return next(p for p in SAMPLES.glob(f"*{name_fragment}*{suffix}"))


# --- Excel: real samples ----------------------------------------------------------------------


@requires_samples
@pytest.mark.parametrize("name", ["62XS_MP1", "MG1CA020_6SAY_MP1"])
def test_excel_sample_maps_honda_s_and_b_with_suffixes_preserved(name: str) -> None:
    records, _ = read_excel_hw_info(_sample(name, ".xlsx"), _CANDIDATES)

    assert len(records) == 20
    assert all(r.honda_part_number.startswith("37820-") for r in records)
    assert all(r.s_number and r.s_number.startswith("0261S") for r in records)
    assert all(r.b_number and r.b_number.startswith("0261B") for r in records)
    assert all(r.b_number.endswith("-00") for r in records)
    assert all(r.source_type is HwInfoSourceType.EXCEL for r in records)


@requires_samples
def test_excel_sample_keeps_predecessor_separate_from_current_s() -> None:
    records, _ = read_excel_hw_info(_sample("62XS_MP1", ".xlsx"), _CANDIDATES)

    assert all(r.predecessor_s_number and r.predecessor_s_number.startswith("0261S") for r in records if r.predecessor_s_number)
    assert all(r.predecessor_s_number != r.s_number for r in records)
    assert any(r.remark for r in records)


@requires_samples
def test_excel_sample_check_flag_column_is_not_read_as_honda_part_number() -> None:
    records, _ = read_excel_hw_info(_sample("62XS_MP1", ".xlsx"), _CANDIDATES)

    assert "3" not in {r.honda_part_number for r in records}


@requires_samples
def test_excel_sample_reports_the_contributing_sheets() -> None:
    _, warnings = read_excel_hw_info(_sample("62XS_MP1", ".xlsx"), _CANDIDATES)

    assert any("more than one sheet" in warning and "MP1" in warning for warning in warnings)


# --- Excel: synthetic layouts ---------------------------------------------------------------


def _workbook_bytes(rows: list[list[object]]) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "MP1"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_header_found_below_title_rows_and_columns_are_not_fixed() -> None:
    data = _workbook_bytes(
        [
            ["Title row"],
            [None],
            ["x", "HONDA Parts No. (Customer SNR)", "Bosch ECU Series P/N", "Bosch ECU Sample P/N (B No.)"],
            [None, "37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00"],
        ]
    )

    records, _ = read_excel_bytes(data, source_name="synthetic.xlsx")

    assert len(records) == 1
    assert records[0].s_number == "0261S10A2Y"
    assert records[0].b_number == "0261B00CE7-00"
    assert records[0].source_row == 4


def test_s_and_b_columns_swapped_in_position_still_map_by_header_name() -> None:
    data = _workbook_bytes(
        [
            ["B number", "S Number", "Customer order number (HW parts number)"],
            ["0261B00DA8-00", "0261S10B58", "37820-6SA-T310-M6"],
        ]
    )

    records, _ = read_excel_bytes(data, source_name="synthetic.xlsx")

    assert records[0].s_number == "0261S10B58"
    assert records[0].b_number == "0261B00DA8-00"


def test_leading_zeros_are_kept_in_identifiers() -> None:
    data = _workbook_bytes(
        [
            ["Customer order number (HW parts number)", "S Number", "B Number"],
            ["37820-00123-M6", "0261S00123", "0261B00123-00"],
        ]
    )

    records, _ = read_excel_bytes(data, source_name="synthetic.xlsx")

    assert records[0].honda_part_number == "37820-00123-M6"
    assert records[0].s_number == "0261S00123"


def test_blank_s_and_b_are_missing_not_inferred_from_neighbours() -> None:
    data = _workbook_bytes(
        [
            ["Customer order number (HW parts number)", "S Number", "B Number"],
            ["37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00"],
            ["37820-62X-ME10-M6", None, None],
        ]
    )

    records, _ = read_excel_bytes(data, source_name="synthetic.xlsx")

    assert records[1].s_number is None
    assert records[1].b_number is None


def test_workbook_without_a_matching_sheet_gives_a_warning_not_a_crash() -> None:
    data = _workbook_bytes([["Notes"], ["Nothing to read here"]])

    records, warnings = read_excel_bytes(data, source_name="synthetic.xlsx")

    assert records == []
    assert any("No data sheet with a Honda part number" in warning for warning in warnings)


def test_unreadable_excel_bytes_raise_a_user_facing_error() -> None:
    with pytest.raises(HwInfoReadError) as raised:
        read_excel_bytes(b"not a workbook", source_name="broken.xlsx")

    assert raised.value.code is HwInfoErrorCode.UNSUPPORTED


def test_unsupported_excel_suffix_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "notes.csv"
    path.write_text("a,b", encoding="utf-8")

    with pytest.raises(HwInfoReadError) as raised:
        read_excel_hw_info(path, ())

    assert raised.value.code is HwInfoErrorCode.UNSUPPORTED


def test_password_protected_workbook_without_candidates_asks_for_a_password(tmp_path: Path, monkeypatch) -> None:
    from app.core.hw_info import excel_reader

    path = tmp_path / "locked.xlsx"
    path.write_bytes(b"encrypted")
    monkeypatch.setattr(excel_reader.encrypted_office, "is_encrypted", lambda _path: True)

    def refuse(_path, _candidates):
        from app.core.office.office_errors import OfficeEncryptionRequired

        raise OfficeEncryptionRequired("password required")

    monkeypatch.setattr(excel_reader.encrypted_office, "decrypt_with_candidates", refuse)

    with pytest.raises(HwInfoReadError) as raised:
        read_excel_hw_info(path, ())

    assert raised.value.code is HwInfoErrorCode.PASSWORD_PROTECTED
    assert str(raised.value) == PASSWORD_PROTECTED_MESSAGE


# --- Email: HTML tables -----------------------------------------------------------------------


_HTML_TABLE = """
<html><body><table>
<tr><th>No.</th><th>BOSCH HW Ident no. (Sachnummer HW)</th><th>BOSCH HW Development Number (B-Nummer)</th>
<th>Customer order number (HW parts number)</th><th>Field 15 Customer part number</th><th>Market</th></tr>
<tr><td>1</td><td>0261S10A2Y</td><td>0261B00CE7</td><td>37820-62X -MD10-M6</td><td>37805-62X-MD10</td><td>Brazil</td></tr>
<tr><td>2</td><td></td><td></td><td>37820-62X -ME10-M6</td><td>37805-62X-ME10</td><td>Brazil</td></tr>
</table></body></html>
"""


def test_html_table_maps_s_b_honda_and_keeps_customer_part_number_separate() -> None:
    warnings: list[str] = []

    records = parse_html_tables(_HTML_TABLE, source_name="m.eml", warnings=warnings)

    assert len(records) == 2
    first = records[0]
    assert first.s_number == "0261S10A2Y"
    assert first.b_number == "0261B00CE7"
    assert first.honda_part_number == "37820-62X -MD10-M6"
    assert first.customer_part_number == "37805-62X-MD10"
    assert first.market == "Brazil"


def test_html_row_with_blank_s_and_b_keeps_the_row_with_missing_values() -> None:
    records = parse_html_tables(_HTML_TABLE, source_name="m.eml", warnings=[])

    assert records[1].s_number is None
    assert records[1].b_number is None


def test_html_table_with_merged_cells_is_reported_not_used() -> None:
    html = _HTML_TABLE.replace("<td>1</td>", '<td colspan="2">1</td>', 1)
    warnings: list[str] = []

    records = parse_html_tables(html, source_name="m.eml", warnings=warnings)

    assert records == []
    assert any("merged cells" in warning for warning in warnings)


def test_html_table_without_a_hw_header_is_skipped() -> None:
    html = "<table><tr><th>Variant</th><th>Market</th></tr><tr><td>5BF-G160</td><td>KG</td></tr></table>"

    assert parse_html_tables(html, source_name="m.eml", warnings=[]) == []


def test_malformed_html_is_reported_without_raising() -> None:
    warnings: list[str] = []

    records = parse_html_tables("", source_name="m.eml", warnings=warnings)

    assert records == []


# --- Email: plain-text tables -----------------------------------------------------------------


_TEXT_TABLE = (
    "Hello,\n"
    "\tVariant\tMarket\tBOSCH HW Ident no.\n"
    "(Sachnummer HW\tBOSCH HW Development Number\n"
    "(B-Nummer)\tCustomer order number\n"
    "(HW parts number)\tField 15 Customer part number\n"
    "1\t5BF-G160\tKG\t 0261S10C2F\t 0261B00E52-00\t37820-5BF-G160-M6\t37820-5BF-G16\n"
)


def test_plain_text_table_with_wrapped_header_is_parsed_by_cell_position() -> None:
    warnings: list[str] = []

    records = parse_plain_text_table(_TEXT_TABLE, source_name="m.msg", warnings=warnings)

    assert len(records) == 1
    assert records[0].honda_part_number == "37820-5BF-G160-M6"
    assert records[0].s_number == "0261S10C2F"
    assert records[0].b_number == "0261B00E52-00"


def test_plain_text_row_with_a_different_cell_count_is_not_guessed() -> None:
    text = _TEXT_TABLE + "2\t5BF-E160\tKE/KG\t0261S10C2E\t37820-5BF-E160-M6\n"
    warnings: list[str] = []

    records = parse_plain_text_table(text, source_name="m.msg", warnings=warnings)

    assert len(records) == 1
    assert any("cell count differs" in warning for warning in warnings)


def test_plain_text_without_a_hw_header_gives_no_records() -> None:
    assert parse_plain_text_table("Just a sentence.\nNo table here.", source_name="m.msg", warnings=[]) == []


# --- Email: sample files -----------------------------------------------------------------------


@requires_samples
@pytest.mark.parametrize(
    ("fragment", "expected_count"),
    [("62XS]", 12), ("5BFT-P0369", 8), ("P0369-5BFW", 8)],
)
def test_eml_html_samples_yield_records_from_html_tables(fragment: str, expected_count: int) -> None:
    path = next(p for p in SAMPLES.glob("*.eml") if fragment in p.name)

    dataset = read_email_hw_info(path, _CANDIDATES)

    assert len(dataset.records) == expected_count
    assert all(r.source_location and r.source_location.startswith("HTML table") for r in dataset.records)
    assert all(r.source_type is HwInfoSourceType.EMAIL for r in dataset.records)


@requires_samples
def test_msg_sample_with_excel_attachment_falls_back_to_the_attachment() -> None:
    path = next(p for p in SAMPLES.glob("*.msg") if "6SAY" in p.name)

    dataset = read_email_hw_info(path, _CANDIDATES)

    assert len(dataset.records) == 20
    assert all(r.source_location and r.source_location.startswith("Attachment") for r in dataset.records)


@requires_samples
def test_msg_sample_plain_text_table_is_used_when_there_is_no_html() -> None:
    path = next(p for p in SAMPLES.glob("*.msg") if "5BFY" in p.name)

    dataset = read_email_hw_info(path, _CANDIDATES)

    assert len(dataset.records) == 2
    assert all(r.s_number and r.s_number.startswith("0261S") for r in dataset.records)


@requires_samples
def test_email_customer_numbers_are_kept_separate_from_honda_numbers() -> None:
    path = next(p for p in SAMPLES.glob("*.eml") if "62XS]" in p.name)

    dataset = read_email_hw_info(path, _CANDIDATES)

    assert all(r.customer_part_number != r.honda_part_number for r in dataset.records)
    assert all(r.customer_part_number for r in dataset.records)


def test_unsupported_email_suffix_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("hello", encoding="utf-8")

    with pytest.raises(Exception, match="Unsupported email file type"):
        read_email_hw_info(path, ())


def test_unreadable_msg_is_reported_as_an_email_error(tmp_path: Path) -> None:
    from app.core.hw_info.email_source import EmailSourceError

    path = tmp_path / "broken.msg"
    path.write_bytes(b"not an outlook file")

    with pytest.raises(EmailSourceError, match="could not be opened"):
        read_email_hw_info(path, ())
