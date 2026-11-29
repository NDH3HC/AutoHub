"""HW Info core rules: normalization, header aliases, record building, duplicates and conflicts, and view behaviour.

All fixtures here are synthetic and contain no personal data. Real sample workbooks and emails are covered in
test_hw_info_sources.py, which is skipped when the samples are not present.
"""

from __future__ import annotations

import pytest

from app.core.hw_info import aliases as A
from app.core.hw_info import view as V
from app.core.hw_info.dataset import build_dataset
from app.core.hw_info.models import HwInfoRecord, HwInfoSourceType
from app.core.hw_info.normalize import (
    b_pattern_matches,
    clean_identifier,
    comparison_key,
    honda_pattern_matches,
    s_pattern_matches,
)
from app.core.hw_info.records import build_record


def _record(
    honda: str,
    s: str | None,
    b: str | None,
    *,
    source: HwInfoSourceType = HwInfoSourceType.EXCEL,
    name: str = "source.xlsx",
    location: str | None = "MP1",
    row: int | None = 18,
    market: str | None = None,
    mp: str | None = None,
) -> HwInfoRecord:
    return HwInfoRecord(
        honda_part_number=honda,
        s_number=s,
        b_number=b,
        customer_part_number=None,
        market=market,
        mp=mp,
        eu_mark=None,
        ss_id=None,
        remark=None,
        predecessor_s_number=None,
        predecessor_b_number=None,
        source_type=source,
        source_name=name,
        source_location=location,
        source_row=row,
    )


# --- normalization -------------------------------------------------------------------------------


def test_display_keeps_spacing_but_removes_line_breaks_and_folds_dashes():
    assert clean_identifier("37820-62X -MD10-M6") == "37820-62X -MD10-M6"
    assert clean_identifier("37820-62X\n-MD10-M6") == "37820-62X -MD10-M6"
    assert clean_identifier("0261B00CE7\u201300") == "0261B00CE7-00"


def test_comparison_key_folds_space_around_hyphen_and_case():
    assert comparison_key("37820-62X -MD10-M6") == comparison_key("37820-62X-MD10-M6")
    assert comparison_key("0261s10a2y") == "0261s10a2y"


def test_leading_zeros_and_suffixes_are_preserved_as_strings():
    assert clean_identifier("0261B00DA8-00") == "0261B00DA8-00"
    assert clean_identifier("00123") == "00123"


def test_blank_values_normalize_to_none():
    assert clean_identifier("   ") is None
    assert clean_identifier(None) is None
    assert comparison_key("") == ""


@pytest.mark.parametrize(
    ("value", "expected"),
    [("37820-6SA-T310-M6", True), ("0261S10B58", False), ("3", False), ("37805-62X-MD10", False)],
)
def test_honda_pattern_accepts_only_37820_prefix(value, expected):
    assert honda_pattern_matches(value) is expected


def test_s_and_b_patterns_are_warnings_not_hard_checks():
    assert s_pattern_matches("0261S10A2Y")
    assert not s_pattern_matches("0261B00CE7")
    assert b_pattern_matches("0261B00CE7-00")
    assert not b_pattern_matches("0261S10A2Y")


# --- header aliases ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "field"),
    [
        ("HONDA Parts No.\n(Customer SNR)", A.HONDA),
        ("Customer order number (HW parts number)", A.HONDA),
        ("Bosch ECU Series P/N", A.S_NUMBER),
        ("BOSCH HW Ident no. (Sachnummer HW)", A.S_NUMBER),
        ("S Number BOSCH HW Ident no. (Sachnummer HW)", A.S_NUMBER),
        ("S Number", A.S_NUMBER),
        ("Bosch ECU Sample P/N \n(B No.)", A.B_NUMBER),
        ("BOSCH HW Development Number (B-Nummer)", A.B_NUMBER),
        ("B number", A.B_NUMBER),
        ("B Number", A.B_NUMBER),
        ("Field 15 Customer part number", A.CUSTOMER_FI),
        ("Field 13 EU Mark", A.EU_MARK),
        ("Field 14 SS ID", A.SS_ID),
        ("Market", A.MARKET),
        ("MPx", A.MP),
        ("Remark", A.REMARK),
        ("Predecessor\nBosch ECU P/N\nCopy Base", A.PREDECESSOR_S),
        ("Predecessor ECU P/N\nRemark of Base", A.REMARK),
    ],
)
def test_confirmed_headers_map_to_one_field(header, field):
    assert A.field_for_header(header) == field


@pytest.mark.parametrize(
    "header",
    [
        "HONDA Parts No.\n[For Contetns check]",
        "FX Number",
        "No.",
        "Variant",
        "",
        "mpx instruction notes",
    ],
)
def test_non_hw_headers_are_not_mapped(header):
    assert A.field_for_header(header) is None


def test_short_aliases_match_exactly_so_mp_never_matches_inside_a_word():
    assert A.field_for_header("Compliance") is None
    assert A.field_for_header("MP") == A.MP


# --- record building -----------------------------------------------------------------------------


def test_record_keeps_s_and_b_by_field_name_not_by_column_order():
    warnings: list[str] = []
    record = build_record(
        {A.B_NUMBER: "0261B00DA8-00", A.S_NUMBER: "0261S10B58", A.HONDA: "37820-6SA-T310-M6"},
        source_type=HwInfoSourceType.EXCEL,
        source_name="a.xlsx",
        source_location="MP1",
        source_row=18,
        warnings=warnings,
    )
    assert record is not None
    assert record.s_number == "0261S10B58"
    assert record.b_number == "0261B00DA8-00"
    assert warnings == []


def test_blank_s_or_b_is_kept_as_missing_and_never_inferred():
    record = build_record(
        {A.HONDA: "37820-62X-MD10-M6", A.S_NUMBER: "0261S10A2Y"},
        source_type=HwInfoSourceType.EMAIL,
        source_name="m.eml",
        source_location="HTML table 1, row 2",
        source_row=2,
        warnings=[],
    )
    assert record is not None
    assert record.s_number == "0261S10A2Y"
    assert record.b_number is None


def test_value_not_matching_honda_pattern_is_rejected_from_the_honda_field():
    warnings: list[str] = []
    record = build_record(
        {A.HONDA: "3", A.S_NUMBER: "0261S10A2Y", A.B_NUMBER: "0261B00CE7-00"},
        source_type=HwInfoSourceType.EXCEL,
        source_name="a.xlsx",
        source_location="MP1",
        source_row=18,
        warnings=warnings,
    )
    assert record is None
    assert any("not used" in warning for warning in warnings)


def test_row_with_s_or_b_but_no_honda_number_is_skipped_with_a_warning():
    warnings: list[str] = []
    record = build_record(
        {A.S_NUMBER: "0261S10A2Y"},
        source_type=HwInfoSourceType.EXCEL,
        source_name="a.xlsx",
        source_location="MP1",
        source_row=20,
        warnings=warnings,
    )
    assert record is None
    assert any("skipped" in warning for warning in warnings)


def test_pattern_failure_keeps_the_raw_value_and_warns():
    warnings: list[str] = []
    record = build_record(
        {A.HONDA: "37820-62X-MD10-M6", A.S_NUMBER: "0261B00CE7"},
        source_type=HwInfoSourceType.EMAIL,
        source_name="m.eml",
        source_location="x",
        source_row=3,
        warnings=warnings,
    )
    assert record is not None
    assert record.s_number == "0261B00CE7"
    assert any("does not start with 0261S" in warning for warning in warnings)


# --- duplicates and conflicts --------------------------------------------------------------------


def test_identical_mappings_merge_and_keep_every_source_location():
    records = [
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00", location="MP1", row=18),
        _record("37820-62X -MD10-M6", "0261S10A2Y", "0261B00CE7-00", location="MPx Instruction", row=19),
    ]
    dataset = build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name="x", warnings=[])
    assert len(dataset.records) == 1
    assert dataset.conflicts == ()
    assert len(dataset.duplicates) == 1
    assert "MP1" in (dataset.records[0].source_location or "")
    assert "MPx Instruction" in (dataset.records[0].source_location or "")


def test_suffix_only_b_difference_is_merged_with_a_warning_not_a_conflict():
    records = [
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00"),
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7", source=HwInfoSourceType.EMAIL, name="m.eml"),
    ]
    warnings: list[str] = []
    dataset = build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name="x", warnings=warnings)
    assert dataset.conflicts == ()
    assert dataset.records[0].b_number == "0261B00CE7-00"
    assert any("differs only by suffix" in warning for warning in warnings)


def test_different_s_number_is_a_conflict_and_every_record_is_kept():
    records = [
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00", location="MP1", row=18),
        _record("37820-62X-MD10-M6", "0261S10A9Z", "0261B00CE7-00", location="MP2", row=18),
    ]
    dataset = build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name="x", warnings=[])
    assert len(dataset.conflicts) == 1
    assert len(dataset.conflicts[0].records) == 2
    assert {r.s_number for r in dataset.records} == {"0261S10A2Y", "0261S10A9Z"}


def test_different_b_base_number_is_a_conflict():
    records = [
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00"),
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE8-00"),
    ]
    dataset = build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name="x", warnings=[])
    assert len(dataset.conflicts) == 1


def test_missing_value_is_not_a_conflict_and_the_complete_mapping_is_kept():
    records = [
        _record("37820-62X-MD10-M6", None, "0261B00CE7-00", location="MP1", row=18),
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00", location="MP2", row=18),
    ]
    dataset = build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name="x", warnings=[])
    assert dataset.conflicts == ()
    assert len(dataset.records) == 1
    assert dataset.records[0].s_number == "0261S10A2Y"


def test_missing_s_on_a_single_record_is_kept_not_dropped():
    dataset = build_dataset(
        [_record("37820-62X-MD10-M6", None, "0261B00CE7-00")],
        source_type=HwInfoSourceType.EXCEL,
        source_name="x",
        warnings=[],
    )
    assert len(dataset.records) == 1
    assert dataset.records[0].s_number is None


# --- view: summary, filters, search, copy --------------------------------------------------------


def _dataset() -> object:
    records = [
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00", market="Brazil", mp="MP1", location="MP1", row=18),
        _record("37820-62X-ME10-M6", None, "0261B00CE8-00", location="MP1", row=19),
        _record("37820-5BF-A350-M6", "0261S10B6F", None, source=HwInfoSourceType.EMAIL, name="m.eml", location="HTML table 1, row 2"),
        _record("37820-6SA-T310-M6", "0261S10B58", "0261B00DA8-00", market="KA/KC", mp="MP2", location="MP1", row=20),
        _record("37820-6SA-T310-M6", "0261S10B99", "0261B00DA8-00", location="MP2", row=21),
    ]
    return build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name="x", warnings=[])


def test_summary_counts_complete_missing_and_conflicts():
    stats = V.summary(_dataset())
    assert stats.records == 5
    assert stats.complete == 3
    assert stats.missing_s == 1
    assert stats.missing_b == 1
    assert stats.conflicts == 1


def test_filters_select_the_expected_rows():
    dataset = _dataset()
    assert len(V.filtered_rows(dataset, V.HwFilter.ALL, "")) == 5
    assert {r.honda_part_number for r in V.filtered_rows(dataset, V.HwFilter.MISSING_S, "")} == {"37820-62X-ME10-M6"}
    assert {r.honda_part_number for r in V.filtered_rows(dataset, V.HwFilter.MISSING_B, "")} == {"37820-5BF-A350-M6"}
    assert {r.honda_part_number for r in V.filtered_rows(dataset, V.HwFilter.CONFLICTS, "")} == {"37820-6SA-T310-M6"}
    assert all(r.source_type is HwInfoSourceType.EMAIL for r in V.filtered_rows(dataset, V.HwFilter.EMAIL, ""))


def test_search_matches_part_number_s_b_market_mp_and_source_name():
    dataset = _dataset()
    assert len(V.filtered_rows(dataset, V.HwFilter.ALL, "0261S10B58")) == 1
    assert len(V.filtered_rows(dataset, V.HwFilter.ALL, "brazil")) == 1
    assert len(V.filtered_rows(dataset, V.HwFilter.ALL, "mp2")) == 1
    assert len(V.filtered_rows(dataset, V.HwFilter.ALL, "m.eml")) == 1


def test_search_terms_must_all_match():
    dataset = _dataset()
    assert len(V.filtered_rows(dataset, V.HwFilter.ALL, "37820-6SA mp2")) == 1
    assert V.filtered_rows(dataset, V.HwFilter.ALL, "37820-6SA brazil") == ()


def test_copy_numbers_uses_only_the_given_rows_and_skips_blanks_and_repeats():
    dataset = _dataset()
    rows = V.filtered_rows(dataset, V.HwFilter.COMPLETE, "")
    assert V.copy_numbers(rows, "s") == "0261S10A2Y\n0261S10B58\n0261S10B99"
    assert V.copy_numbers(rows, "b") == "0261B00CE7-00\n0261B00DA8-00"
    assert V.copy_numbers([], "s") == ""


def test_copy_numbers_skips_missing_values():
    rows = [_record("37820-62X-ME10-M6", None, "0261B00CE8-00")]
    assert V.copy_numbers(rows, "s") == ""
    assert V.copy_numbers(rows, "b") == "0261B00CE8-00"


def test_copy_table_writes_missing_values_as_dash_and_uses_only_given_rows():
    rows = [_record("37820-62X-ME10-M6", None, "0261B00CE8-00", source=HwInfoSourceType.EMAIL, name="m.eml")]
    text = V.copy_table(rows)
    lines = text.splitlines()
    assert lines[0] == "Honda Part Number\tS Number\tB Number\tMarket\tMP\tSource"
    assert lines[1] == "37820-62X-ME10-M6\t-\t0261B00CE8-00\t-\t-\tEmail"
    assert len(lines) == 2
