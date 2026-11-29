"""Step 4: variant-oriented System Matrix view (core view and page).

Synthetic cases need no password. Sample cases read the CR workbooks and need ECU_INFO_SAMPLE_PASSWORD.
Nothing is printed; the password is only read from the environment.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QTableWidget

from app.core.system_matrix.models import (
    MetadataRow,
    MatrixVariant,
    SectionOption,
    SystemMatrixSection,
    SystemMatrixWorkbook,
)
from app.core.system_matrix.variant_view import build_variant_view
from app.system_matrix.pages import SystemMatrixPage, SystemMatrixSession

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "SystemMatrix"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")
requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample workbooks")


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _synthetic() -> SystemMatrixWorkbook:
    door = SystemMatrixSection(
        code="SY001-1",
        name="DOOR TYPE",
        normalized_name="door type",
        source_row=10,
        options=(
            SectionOption(label="4 DOOR", auxiliary_code="1", source_row=11, values_by_variant=("O", "", "O")),
            SectionOption(label="5 DOOR", auxiliary_code="2", source_row=12, values_by_variant=("", "O", "")),
        ),
    )
    fuel = SystemMatrixSection(
        code="SY002-1",
        name="FUEL TYPE",
        normalized_name="fuel type",
        source_row=20,
        options=(SectionOption(label="GASOLINE", auxiliary_code=None, source_row=21, values_by_variant=("NY", "", "")),),
    )
    return SystemMatrixWorkbook(
        cr_name="cr.xlsx",
        embedded_name="embedded.xlsx",
        variants=(
            MatrixVariant(column="F", part_number="37820-AAA-M6"),
            MatrixVariant(column="G", part_number="37820-BBB-M6"),
            MatrixVariant(column="H", part_number="37820-CCC-M6"),
        ),
        items=(),
        ecu_ids=(),
        sections=(door, fuel),
        header_metadata=(
            MetadataRow(label="\u91cf\u7523\u90e8\u756a", group=None, source_row=3, values_by_variant=("37820-AAA-M6", "37820-BBB-M6", "37820-CCC-M6")),
        ),
        footer_metadata=(
            MetadataRow(label="HARD TYPE", group=None, source_row=40, values_by_variant=("MG1", "MG1", "MG1")),
            MetadataRow(label="EU-MARK", group=None, source_row=41, values_by_variant=("7C8", "7C8", "7C8")),
            MetadataRow(label="EU-MARK\u78ba\u8a8d", group=None, source_row=42, values_by_variant=("\u2714", "\u2714", "\u2714")),
        ),
    )


def test_view_selects_the_variant_part_number_and_its_section_values():
    view = build_variant_view(_synthetic(), 1)

    assert view.part_number == "37820-BBB-M6"
    by_name = {value.section_name: value for value in view.sections}
    assert by_name["DOOR TYPE"].selected_value == "5 DOOR"
    assert by_name["DOOR TYPE"].auxiliary_code == "2"
    assert by_name["FUEL TYPE"].selected_value is None


def test_unresolved_and_non_marker_values_are_none_not_guessed():
    view = build_variant_view(_synthetic(), 0)

    fuel = next(value for value in view.sections if value.section_name == "FUEL TYPE")
    assert fuel.selected_value is None
    assert fuel.selected_values == ()


def test_general_information_uses_exact_labels_so_eu_mark_confirmation_is_not_eu_mark():
    view = build_variant_view(_synthetic(), 0)

    general = {field.label: field.value for field in view.general}
    assert general["EU-MARK"] == "7C8"
    assert general["Hard Type"] == "MG1"
    assert general["Part Number"] == "37820-AAA-M6"
    assert "EU-MARK確認" not in general


def test_out_of_range_variant_is_rejected():
    with pytest.raises(IndexError):
        build_variant_view(_synthetic(), 3)


def test_variant_page_shows_selected_variant_and_switching_updates_the_sections(qapp):
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(_synthetic())
        qapp.processEvents()

        assert page._selected_header.text() == "Selected variant: 37820-AAA-M6"
        assert page._section_table.rowCount() == 2
        assert page._section_table.item(0, 2).text() == "4 DOOR"
        assert page._section_table.item(1, 2).text() == "-"

        page._variant_picker.setCurrentIndex(1)
        qapp.processEvents()

        assert page._selected_header.text() == "Selected variant: 37820-BBB-M6"
        assert page._section_table.item(0, 2).text() == "5 DOOR"
        assert page._section_table.item(0, 3).text() == "2"
    finally:
        page.deleteLater()


def test_search_filters_the_section_table_by_name_value_and_part_number(qapp):
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(_synthetic())
        qapp.processEvents()

        page._on_search("door")
        qapp.processEvents()
        assert page._section_table.rowCount() == 1

        page._on_search("4 door")
        qapp.processEvents()
        assert page._section_table.rowCount() == 1
        assert page._section_table.item(0, 1).text() == "DOOR TYPE"

        page._on_search("no-such-value")
        qapp.processEvents()
        assert page._section_table.rowCount() == 0
    finally:
        page.deleteLater()


def test_general_information_and_section_columns_are_present(qapp):
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(_synthetic())
        qapp.processEvents()

        headers = [page._section_table.horizontalHeaderItem(i).text() for i in range(page._section_table.columnCount())]
        assert headers == ["Code", "Information", "Selected value", "Aux"]
        assert page._general.rowCount() > 0
    finally:
        page.deleteLater()


@requires_samples
def test_sample_variant_view_lists_every_section_for_the_selected_variant(qapp):
    from app.core.system_matrix.reader import read_system_matrix

    workbook = read_system_matrix(SAMPLES / "CR-GDI-HG27B-SY009-3.xlsx", (PASSWORD,))
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(workbook)
        qapp.processEvents()

        assert page._section_table.rowCount() == len(workbook.sections)
        assert page._variant_picker.count() == len(workbook.variants)
    finally:
        page.deleteLater()
