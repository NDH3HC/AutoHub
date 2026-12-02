"""System Matrix page checks: Test navigation, Option visibility, and the '-' placeholder.

Sample-backed tests need ECU_INFO_SAMPLE_PASSWORD; the navigation and the in-memory tests do not.
The password is injected directly, so Windows Credential Manager is never touched. Nothing is printed.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QTableWidget

from app.core.system_matrix.models import EcuIdVariant, MatrixItem, MatrixVariant, SystemMatrixWorkbook
from app.system_matrix.pages import SystemMatrixPage, SystemMatrixSession
from app.testing.module import build_test_module

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "SystemMatrix"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")
requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample workbooks")


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _workbook(items: tuple[MatrixItem, ...]) -> SystemMatrixWorkbook:
    variants = (MatrixVariant(column="F", part_number="37820-5BF -A350-M6"),)
    return SystemMatrixWorkbook(
        cr_name="cr.xlsx",
        embedded_name="embedded.xlsx",
        variants=variants,
        items=items,
        ecu_ids=(EcuIdVariant(column="F", part_number="37820-5BF -A350-M6", fields=()),),
    )


def _headers(table: QTableWidget) -> list[str]:
    return [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())]


def test_system_matrix_is_a_test_navigation_entry_after_ecu_info() -> None:
    module = build_test_module(lambda _module, _entry: None)
    assert [entry.key for entry in module.navigation] == ["overview", "ecu_info", "system_matrix", "hw_info", "kom_info", "mastersheet"]
    system_matrix = next(entry for entry in module.navigation if entry.key == "system_matrix")
    assert system_matrix.label == "System Matrix"
    assert system_matrix.group == "Project Data"


def test_option_column_is_hidden_when_unavailable_for_the_whole_workbook(qapp) -> None:
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(_workbook((MatrixItem(8, "A00", "ENG MODEL", None, ("O",)),)))
        qapp.processEvents()
        assert "Option" not in _headers(page._table)
        assert "Option not available" in page._summary.text()
    finally:
        page.deleteLater()


def test_option_column_is_shown_with_dash_for_rows_without_a_value(qapp) -> None:
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(
            _workbook(
                (
                    MatrixItem(8, "E00", "ECU TYPE", "C", ("O",)),
                    MatrixItem(9, "E00", "ECU TYPE", None, ("O",)),
                )
            )
        )
        qapp.processEvents()
        headers = _headers(page._table)
        assert "Option" in headers
        column = headers.index("Option")
        assert page._table.item(0, column).text() == "C"
        assert page._table.item(1, column).text() == "-"
    finally:
        page.deleteLater()


def test_search_matches_category_description_and_option(qapp) -> None:
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(
            _workbook(
                (
                    MatrixItem(8, "A00", "ENG MODEL", None, ("O",)),
                    MatrixItem(9, "E00", "ECU TYPE", None, ("O",)),
                )
            )
        )
        page._on_search("ecu type")
        qapp.processEvents()
        assert page._table.rowCount() == 1
        assert page._table.item(0, 0).text() == "E00"
    finally:
        page.deleteLater()


@requires_samples
def test_no_option_sample_hides_the_option_column_in_the_page(qapp) -> None:
    from app.core.system_matrix.reader import read_system_matrix

    workbook = read_system_matrix(SAMPLES / "CR-GDI-HG27B-SY009-3.xlsx", (PASSWORD,))
    session = SystemMatrixSession()
    page = SystemMatrixPage(session)
    try:
        session.apply(workbook)
        qapp.processEvents()
        assert "Option" not in _headers(page._table)
        assert page._table.columnCount() == 2 + len(workbook.variants)
    finally:
        page.deleteLater()
