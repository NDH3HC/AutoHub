"""Step 3: variant metadata kept separate from sections and options.

Sample cases read the six CR workbooks and are skipped unless ECU_INFO_SAMPLE_PASSWORD is set.
Expected labels were measured from the samples; Japanese labels are written as escapes.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.system_matrix import reader

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "data" / "samples" / "SystemMatrix"
_PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD")
requires_password = pytest.mark.skipif(not _PASSWORD, reason="ECU_INFO_SAMPLE_PASSWORD not set")
_SAMPLE_FILES = sorted(SAMPLE_DIR.glob("CR-*.xlsx")) if SAMPLE_DIR.exists() else []

# Japanese labels: \u91cf\u7523\u90e8\u756a = mass production part no., \u8a66\u4f5c\u90e8\u756a = prototype part no.,
# \u4ed5\u5411\u3051 = destination, \u4ee3\u8868\u56fd = represented country.
MASS = "\u91cf\u7523\u90e8\u756a"
PROTO = "\u8a66\u4f5c\u90e8\u756a"
DEST = "\u4ed5\u5411\u3051"
COUNTRY = "\u4ee3\u8868\u56fd"

# Measured on each sample: (header labels, footer labels), in row order.
_EXPECTED = {
    "SY009-3": (
        [MASS, PROTO, DEST, COUNTRY],
        ["New DWG. No.", "New DWG. No.", "HARD TYPE", "SS-ID", "EU-MARK", "MP NO", "EU-MARK\u78ba\u8a8d"],
    ),
    "SY009-4": (
        [MASS, PROTO, DEST, COUNTRY],
        ["New DWG. No.", "\u4e92\u63db\u6027", "Old DWG. No.", "New DWG. No.", "HARD TYPE", "SS-ID", "EU-MARK", "MP NO", "EU-MARK\u78ba\u8a8d"],
    ),
    "SY004-2": (
        [MASS, PROTO, DEST, COUNTRY],
        ["New DWG No", "\u4e92\u63db\u6027", "Old DWG No", "New DWG No", "SSID", "EU-MARK", "MP No", "EU-MARK\u78ba\u8a8d"],
    ),
    "SY006-0": (
        [MASS, DEST],
        ["New DWG No", "\u4e92\u63db\u6027", "Old DWG No", "SSID", "EU-MARK", "MP No"],
    ),
    "SY008-0": (
        [MASS, DEST],
        ["New DWG No", "\u4e92\u63db\u6027", "Old DWG No", "SSID", "EU-MARK", "MP No"],
    ),
    "SY007-2": (
        [MASS, PROTO, DEST, COUNTRY],
        ["New DWG. No.", "New DWG. No.", "HARDWARE TYPE", "HARDWARE VARIATION", "SS-ID", "EU-MARK", "EU-MARK\u78ba\u8a8d"],
    ),
}


def _expected_for(path: Path):
    return next(value for key, value in _EXPECTED.items() if key in path.name)


@requires_password
@pytest.mark.parametrize("path", _SAMPLE_FILES, ids=lambda p: p.name[:20])
def test_header_and_footer_metadata_match_the_measured_labels(path: Path):
    workbook = reader.read_system_matrix(path, (_PASSWORD,), path.name)
    header_labels, footer_labels = _expected_for(path)

    assert [row.label for row in workbook.header_metadata] == header_labels
    assert [row.label for row in workbook.footer_metadata] == footer_labels


@requires_password
@pytest.mark.parametrize("path", _SAMPLE_FILES, ids=lambda p: p.name[:20])
def test_metadata_is_never_an_option_or_a_section_row(path: Path):
    workbook = reader.read_system_matrix(path, (_PASSWORD,), path.name)
    structural_rows = {section.source_row for section in workbook.sections}
    structural_rows |= {option.source_row for section in workbook.sections for option in section.options}

    metadata_rows = {row.source_row for row in workbook.header_metadata + workbook.footer_metadata}
    assert metadata_rows.isdisjoint(structural_rows)


@requires_password
@pytest.mark.parametrize("path", _SAMPLE_FILES, ids=lambda p: p.name[:20])
def test_metadata_values_are_raw_per_variant_and_match_the_variant_count(path: Path):
    workbook = reader.read_system_matrix(path, (_PASSWORD,), path.name)

    for row in workbook.header_metadata + workbook.footer_metadata:
        assert len(row.values_by_variant) == len(workbook.variants)


@requires_password
def test_eu_mark_confirmation_is_kept_separate_from_eu_mark():
    path = next(p for p in _SAMPLE_FILES if "SY009-3" in p.name)
    workbook = reader.read_system_matrix(path, (_PASSWORD,), path.name)

    labels = [row.label for row in workbook.footer_metadata]
    assert "EU-MARK" in labels
    assert "EU-MARK\u78ba\u8a8d" in labels
    assert labels.count("EU-MARK") == 1


@requires_password
def test_feature_table_header_is_not_kept_as_variant_metadata():
    path = next(p for p in _SAMPLE_FILES if "SY006-0" in p.name)
    workbook = reader.read_system_matrix(path, (_PASSWORD,), path.name)

    assert all(row.label != "FEATURE" for row in workbook.header_metadata)
    assert all("COND" not in row.group for row in workbook.header_metadata if row.group)
