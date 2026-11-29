"""Reads every ECU Info Sheet sample under data/samples/EcuInfoSheet and checks the typed result.

The sample workbooks are password protected. The shared AutoHub workbook password is used when present in the
ECU_INFO_SAMPLE_PASSWORD environment variable; otherwise the tests that need the samples are skipped. The password
is never printed, logged or stored in a file.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.ecu_info.errors import EcuInfoError
from app.core.ecu_info.grid import SheetGrid
from app.core.ecu_info.models import EcuInfoSheet
from app.core.ecu_info.parser import parse_factory_event, read_engine_family
from app.core.ecu_info.reader import read_ecu_info_sheet

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "EcuInfoSheet"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")

# Expected facts per sample, taken from the source workbooks. These pin the real data, not invented values.
EXPECTED = {
    "CR-GDI-HG27B-SY010-2.xlsx": {"my": "27.0MY", "project": "62XS", "engine": "AP2 FFV", "groups": 1, "variants": 6},
    "CR-GDI-HG27B-SY010-3.xlsx": {"my": "27.0MY", "project": "62XS", "engine": "AP2 FFV", "groups": 1, "variants": 6},
    "CR-GDI-HG27B-SY010-4.xlsx": {"my": "27.0MY", "project": "62XS", "engine": "AP2 FFV", "groups": 1, "variants": 6},
    "CR-GDI-HG27B-SY010-5.xlsx": {"my": "27.0MY", "project": "62XS", "engine": "AP2 FFV", "groups": 1, "variants": 6},
    "CR-GDI-HGMI01-SY007-0.xlsx": {"my": "19", "project": "5BFW", "engine": "AP4T", "groups": 2, "variants": 4},
    "CR-GDI-HGMI01-SY009-0.xlsx": {"my": "18", "project": "5BFY", "engine": "", "groups": 1, "variants": 2},
    "CR-PFI-HG28A-SY012-1.xlsx": {"my": "28.0MY", "project": "6SAY", "engine": "NP1", "groups": 1, "variants": 6},
    "CR-PFI-HG28A-SY012-2.xlsx": {"my": "28.0MY", "project": "6SAW/X", "engine": "NP1", "groups": 1, "variants": 9},
}

requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample workbooks")


def _sample(name: str) -> Path:
    path = SAMPLES / name
    if not path.exists():
        pytest.skip(f"sample {name} is not present")
    return path


# --- every sample file ---------------------------------------------------------------

@requires_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_sample_reads_into_typed_model(name: str) -> None:
    sheet = read_ecu_info_sheet(_sample(name), (PASSWORD,))
    expected = EXPECTED[name]
    assert isinstance(sheet, EcuInfoSheet)
    assert sheet.source_name == name
    assert sheet.my == expected["my"]
    assert sheet.project == expected["project"]
    assert sheet.engine_family == expected["engine"]
    assert len(sheet.groups) == expected["groups"]
    assert sheet.variant_count == expected["variants"]


@requires_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_variant_has_part_number_and_calibration_id(name: str) -> None:
    sheet = read_ecu_info_sheet(_sample(name), (PASSWORD,))
    for group in sheet.groups:
        assert group.event
        assert group.variants
        for variant in group.variants:
            assert variant.main.part_number
            assert variant.main.calibration_id
            assert variant.main.mp


@requires_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_variant_rows_are_within_the_factory_event_table(name: str) -> None:
    sheet = read_ecu_info_sheet(_sample(name), (PASSWORD,))
    rows = [variant.excel_row for group in sheet.groups for variant in group.variants]
    assert rows == sorted(rows)
    assert len(rows) == len(set(rows))
    assert all(21 <= row <= 45 for row in rows)


# --- specific sample facts -----------------------------------------------------------

@requires_samples
def test_two_group_sample_splits_on_event_boundaries() -> None:
    sheet = read_ecu_info_sheet(_sample("CR-GDI-HGMI01-SY007-0.xlsx"), (PASSWORD,))
    assert [group.mp for group in sheet.groups] == ["MP4", "MP6"]
    assert [[v.excel_row for v in group.variants] for group in sheet.groups] == [[21, 22], [23, 24]]


@requires_samples
def test_group_attributes_come_from_the_group_head_row() -> None:
    sheet = read_ecu_info_sheet(_sample("CR-GDI-HGMI01-SY007-0.xlsx"), (PASSWORD,))
    labels = {attribute.label: attribute.value for attribute in sheet.groups[0].attributes}
    assert labels["ECU hard type"] == "Mass Production"
    assert labels["CCP CAN1 or CCP CAN2"] == "CAN1"


@requires_samples
def test_boot_security_keys_are_mapped_from_sk1_to_sk3() -> None:
    sheet = read_ecu_info_sheet(_sample("CR-GDI-HGMI01-SY007-0.xlsx"), (PASSWORD,))
    boot = sheet.groups[0].variants[0].boot
    assert boot.sk1 == "3670"
    assert boot.sk2 == "2576"
    assert boot.sk3 == "4E66"


@requires_samples
def test_container_fields_are_read_from_the_container_span() -> None:
    sheet = read_ecu_info_sheet(_sample("CR-GDI-HGMI01-SY007-0.xlsx"), (PASSWORD,))
    container = sheet.groups[0].variants[0].container
    assert container.destination == "KU"
    assert container.description == "37820-5BF-U140-M6"


@requires_samples
def test_factory_event_rows_stop_before_the_tester_output_block() -> None:
    for name in EXPECTED:
        sheet = read_ecu_info_sheet(_sample(name), (PASSWORD,))
        assert all(variant.excel_row < 33 for group in sheet.groups for variant in group.variants), name


# --- negative and edge cases (no sample files needed) -------------------------------

def _grid(rows: list[list[object]]) -> SheetGrid:
    return SheetGrid(rows, 1, 1)


def test_missing_header_row_raises_a_clear_error() -> None:
    with pytest.raises(EcuInfoError, match="header row"):
        parse_factory_event(_grid([["nothing", "here"]]), source_name="x.xlsx")


def test_header_without_variant_rows_raises_a_clear_error() -> None:
    header = ["Event", "MP No.", "Part No.", "Calibration ID", "Diagnosis ID"]
    with pytest.raises(EcuInfoError):
        parse_factory_event(_grid([header]), source_name="x.xlsx")


def test_engine_family_is_blank_when_no_entry_is_yes() -> None:
    rows = [["Engine family", "Vehicle project"], ["no", "no"], ["Confirm at project kickoff", None]]
    assert read_engine_family(_grid(rows)) == ""


def test_engine_family_returns_the_yes_entry() -> None:
    rows = [
        ["Engine family", None, "Vehicle project"],
        ["no", "AP4T", "no"],
        ["YES", "AP2 FFV\n(4-cyl)", "no"],
        ["Confirm at project kickoff", None, None],
    ]
    assert read_engine_family(_grid(rows)) == "AP2 FFV"


def test_reader_rejects_a_file_that_is_not_a_cr_workbook(tmp_path: Path) -> None:
    bogus = tmp_path / "not-a-workbook.xlsx"
    bogus.write_bytes(b"plain text, not an office file")
    with pytest.raises(EcuInfoError):
        read_ecu_info_sheet(bogus, ())


def test_encrypted_sample_without_a_password_reports_the_requirement() -> None:
    sample = SAMPLES / "CR-GDI-HG27B-SY010-2.xlsx"
    if not sample.exists():
        pytest.skip("sample not present")
    with pytest.raises(EcuInfoError, match="password protected"):
        read_ecu_info_sheet(sample, ())
