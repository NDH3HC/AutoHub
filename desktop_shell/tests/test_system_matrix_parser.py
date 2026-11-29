"""System Matrix parsing checks, run against the real sample workbooks and small in-memory workbooks.

The samples need the shared workbook password from ECU_INFO_SAMPLE_PASSWORD; without it the sample-backed tests are
skipped. Option is only reported where a reliable COND header exists; elsewhere it must be None, never guessed.
Nothing is written to disk and no password is printed.
"""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

import openpyxl
import pytest

from app.core.ecu_info.grid import SheetGrid
from app.core.system_matrix import parser
from app.core.system_matrix.errors import SystemMatrixError
from app.core.system_matrix.models import SystemMatrixWorkbook
from app.core.system_matrix.reader import read_system_matrix

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "SystemMatrix"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")

# Option (COND header) is genuinely present only in these two .xlsm structures.
OPTION_SAMPLES = ("CR-GDI-HGMI01-SY006-0.xlsx", "CR-GDI-HGMI01-SY008-0.xlsx")
# No COND header: Option must stay None. SY009-3, SY009-4 and SY007-2 carry "New DWG. No." labels.
NO_OPTION_SAMPLES = ("CR-GDI-HG27B-SY009-3.xlsx", "CR-GDI-HG27B-SY009-4.xlsx", "CR-GDI-HGMI01-SY004-2.xlsx", "CR-PFI-HG28A-SY007-2.xlsx")
ALL_SAMPLES = OPTION_SAMPLES + NO_OPTION_SAMPLES
# Expected variant counts from the workbooks (matrix sheet header row, identical to the ECUID sheet's).
EXPECTED_VARIANTS = {
    "CR-GDI-HG27B-SY009-3.xlsx": 6,
    "CR-GDI-HG27B-SY009-4.xlsx": 6,
    "CR-GDI-HGMI01-SY004-2.xlsx": 17,
    "CR-GDI-HGMI01-SY006-0.xlsx": 10,
    "CR-GDI-HGMI01-SY008-0.xlsx": 9,
    "CR-PFI-HG28A-SY007-2.xlsx": 6,
}

requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample workbooks")


def _sample(name: str) -> Path:
    path = SAMPLES / name
    if not path.exists():
        pytest.skip(f"sample {name} is not present")
    return path


def _workbook(name: str) -> SystemMatrixWorkbook:
    return read_system_matrix(_sample(name), (PASSWORD,))


# --- Option: detection, None fallback, and the New DWG. No. guard ----------------------------------

@requires_samples
@pytest.mark.parametrize("name", OPTION_SAMPLES)
def test_option_is_detected_from_the_cond_header(name: str) -> None:
    workbook = _workbook(name)
    options = [item.option for item in workbook.items if item.option is not None]
    assert options, f"{name}: COND header present, so option values must be read"
    assert all(re.fullmatch(r"[A-Z0-9]{1,3}", value) for value in options), "option values are short codes"
    assert "New DWG. No." not in options
    assert "SOFTWARE" not in options


@requires_samples
@pytest.mark.parametrize("name", NO_OPTION_SAMPLES)
def test_option_is_none_when_no_cond_header_exists(name: str) -> None:
    workbook = _workbook(name)
    assert workbook.items
    assert all(item.option is None for item in workbook.items)


@requires_samples
@pytest.mark.parametrize("name", ("CR-GDI-HG27B-SY009-3.xlsx", "CR-GDI-HG27B-SY009-4.xlsx", "CR-PFI-HG28A-SY007-2.xlsx"))
def test_new_dwg_no_label_is_never_read_as_option(name: str) -> None:
    workbook = _workbook(name)
    assert all(item.option != "New DWG. No." for item in workbook.items)
    assert all(item.option is None for item in workbook.items)


@requires_samples
def test_option_none_means_warning_is_recorded() -> None:
    workbook = _workbook("CR-PFI-HG28A-SY007-2.xlsx")
    assert any("Option was not available" in message for message in workbook.warnings)


@requires_samples
@pytest.mark.parametrize("name", OPTION_SAMPLES)
def test_option_available_workbooks_have_no_unavailable_warning(name: str) -> None:
    workbook = _workbook(name)
    assert not any("Option was not available" in message for message in workbook.warnings)


# --- every sample: category, description, variants and marks still parse ----------------------------

@requires_samples
@pytest.mark.parametrize("name", ALL_SAMPLES)
def test_every_sample_parses_variants_categories_and_descriptions(name: str) -> None:
    workbook = _workbook(name)
    assert len(workbook.variants) == EXPECTED_VARIANTS[name]
    assert all(variant.part_number for variant in workbook.variants)
    assert len(workbook.categories) >= 10
    assert all(item.category for item in workbook.items)
    assert all(item.description for item in workbook.items)


@requires_samples
@pytest.mark.parametrize("name", ALL_SAMPLES)
def test_every_sample_marks_match_the_variant_count(name: str) -> None:
    workbook = _workbook(name)
    assert all(len(item.marks) == len(workbook.variants) for item in workbook.items)
    assert any("O" in item.marks for item in workbook.items)


@requires_samples
@pytest.mark.parametrize("name", ALL_SAMPLES)
def test_every_sample_has_ecu_id_entries_for_each_variant(name: str) -> None:
    workbook = _workbook(name)
    assert len(workbook.ecu_ids) == len(workbook.variants)
    assert all(variant.fields for variant in workbook.ecu_ids)


@requires_samples
def test_ecu_id_values_keep_leading_zeros_as_text() -> None:
    workbook = _workbook("CR-GDI-HGMI01-SY004-2.xlsx")
    values = {field.label: field.value for field in workbook.ecu_ids[0].fields}
    assert values["ECU Type ID (Hi)"] == "00"
    assert values["Variant management"] == "0"
    assert all(isinstance(field.value, str) for variant in workbook.ecu_ids for field in variant.fields)


@requires_samples
def test_variant_part_numbers_are_strings_with_their_original_text() -> None:
    workbook = _workbook("CR-GDI-HGMI01-SY004-2.xlsx")
    assert workbook.variants[0].part_number == "37820-5BF -A350-M6"
    assert workbook.variants[0].column == "F"


# --- the matrix parser on synthetic grids (no sample files) -----------------------------------------

def _grid(rows: list[list[object]]) -> SheetGrid:
    return SheetGrid(rows, 1, 1)


def test_no_variant_columns_raises_a_clear_error() -> None:
    with pytest.raises(SystemMatrixError, match="no variant columns"):
        parser.parse_matrix(_grid([["A00", "ITEM", "", "", "", "", "x"]]))


def test_option_is_none_without_a_cond_header_in_a_synthetic_matrix() -> None:
    header = ["", "", "", "", "", "37820-5BF -A350-M6", "37820-5BF -A410-M6"]
    body = [
        ["A00", "ENG MODEL", "", "", "", "O", ""],
        ["", "AP4 2.0 PI AEP", "1", "", "", "O", "O"],
    ]
    _, items = parser.parse_matrix(_grid([header, *body]))
    assert len(items) == 2
    assert all(item.option is None for item in items)
    assert items[0].category == "A00"
    assert items[1].category == "A00"


def test_option_is_read_from_a_cond_header_in_a_synthetic_matrix() -> None:
    header = ["", "ITEM/NAME", "COND", "IND", "FEATURE", "37820-5BF -A350-M6", "37820-5BF -A410-M6"]
    body = [
        ["", "", "", "", "A00", None, None],
        ["", "AP4 2.0 PI AEP", "J", "1", None, "O", None],
        ["", "AP4 2.0T (PREM)", "K", "2", None, None, "O"],
    ]
    rows = [header, *body]
    _, items = parser.parse_matrix(_grid(rows))
    assert [item.option for item in items] == ["J", "K"]


def test_ambiguous_cond_headers_give_option_none() -> None:
    header = ["", "ITEM/NAME", "COND", "COND", "", "37820-5BF -A350-M6"]
    body = [["A00", "ENG MODEL", "J", "J", "", "O"]]
    _, items = parser.parse_matrix(_grid([header, *body]))
    assert all(item.option is None for item in items)


# --- reader: missing and malformed workbooks -------------------------------------------------------

def _xlsx(sheets: dict[str, list[list[object]]]) -> bytes:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_missing_embedded_workbook_is_reported(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    from app.core.system_matrix import reader

    monkeypatch.setattr(reader, "_has_attachments_sheet", lambda package: True)
    monkeypatch.setattr(reader, "_embedded_candidates", lambda package: [])
    cr = tmp_path / "cr.xlsx"
    cr.write_bytes(_xlsx({"Sheet": [["x"]]}))
    with pytest.raises(SystemMatrixError, match="No embedded System Matrix"):
        read_system_matrix(cr, ())


def test_malformed_cr_workbook_is_reported(tmp_path: Path) -> None:
    bogus = tmp_path / "not-a-workbook.xlsx"
    bogus.write_bytes(b"plain text, not an office file")
    with pytest.raises(SystemMatrixError):
        read_system_matrix(bogus, ())


def test_two_matching_embedded_workbooks_are_rejected(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    from app.core.system_matrix import reader

    matching = _xlsx({"System matrix": [["x"]], "ECUID matrix": [["y"]]})
    monkeypatch.setattr(reader, "_has_attachments_sheet", lambda package: True)
    monkeypatch.setattr(
        reader,
        "_embedded_candidates",
        lambda package: [("xl/embeddings/a.xlsx", matching), ("xl/embeddings/b.xlsx", matching)],
    )
    cr = tmp_path / "cr.xlsx"
    cr.write_bytes(_xlsx({"Sheet": [["x"]]}))
    with pytest.raises(SystemMatrixError, match="More than one embedded workbook"):
        read_system_matrix(cr, ())
