"""HW Info UI checks: Test navigation, loading state, summary counts, search and filter, copy and visible gaps.

The page is driven with synthetic datasets built from the core rules, so no sample files or passwords are needed.
Background reads are exercised by calling the worker's run() directly, so no thread timing is involved.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QTableWidget

from app.core.hw_info.dataset import build_dataset
from app.core.hw_info.models import HwInfoRecord, HwInfoSourceType
import threading

from app.hw_info.pages import HwInfoPage, HwInfoSession, _read_operation
from app.jobs.office_job import OfficeJobContext, OfficeJobFailure


def _run_read(path: Path):  # noqa: ANN202
    """Run the read operation inline with a context that never cancels; returns the value or raises."""
    return _read_operation(path)(OfficeJobContext(threading.Event(), lambda _text: None))
from app.testing.module import build_test_module


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _record(
    honda: str,
    s: str | None,
    b: str | None,
    *,
    source: HwInfoSourceType = HwInfoSourceType.EXCEL,
    name: str = "source.xlsx",
    location: str = "MP1",
    row: int = 18,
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


def _dataset():
    records = [
        _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00", market="Brazil", mp="MP1"),
        _record("37820-62X-ME10-M6", None, "0261B00CE8-00", row=19),
        _record("37820-5BF-A350-M6", "0261S10B6F", None, source=HwInfoSourceType.EMAIL, name="m.eml", location="HTML table 1, row 2"),
        _record("37820-6SA-T310-M6", "0261S10B58", "0261B00DA8-00", market="KA/KC", mp="MP2", row=20),
        _record("37820-6SA-T310-M6", "0261S10B99", "0261B00DA8-00", row=21),
    ]
    return build_dataset(records, source_type=HwInfoSourceType.EXCEL, source_name="workbook.xlsx", warnings=[])


def _headers(table: QTableWidget) -> list[str]:
    return [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())]


def _page(qapp) -> HwInfoPage:
    session = HwInfoSession()
    return HwInfoPage(session)


# --- navigation -----------------------------------------------------------------------------------


def test_hw_info_appears_under_test_navigation_before_kom_info() -> None:
    module = build_test_module(lambda _module, _entry: None)

    keys = [entry.key for entry in module.navigation]
    assert keys.index("hw_info") + 1 == keys.index("kom_info")
    hw = next(entry for entry in module.navigation if entry.key == "hw_info")
    assert hw.label == "HW Info"
    assert hw.group == "Project Data"


def test_hw_info_page_is_built_from_the_test_module_factory(qapp) -> None:
    module = build_test_module(lambda _module, _entry: None)
    entry = next(e for e in module.navigation if e.key == "hw_info")

    page = module.page_factory(module, entry)
    try:
        assert isinstance(page, HwInfoPage)
    finally:
        page.deleteLater()


def test_existing_test_views_keep_their_keys_and_order() -> None:
    module = build_test_module(lambda _module, _entry: None)

    assert [entry.key for entry in module.navigation][:5] == ["overview", "ecu_info", "system_matrix", "hw_info", "kom_info"]


# --- loading state ----------------------------------------------------------------------------------


def test_reading_shows_progress_and_disables_open_then_restores_on_failure(qapp, monkeypatch) -> None:
    page = _page(qapp)
    try:
        page._on_read_started("Reading Excel workbook...")
        qapp.processEvents()

        assert page._progress.isHidden() is False
        assert page._open.isEnabled() is False
        assert page._status.text() == "Reading Excel workbook..."

        page._on_read_failed("This workbook is password protected.")
        page._on_read_finished_state()

        assert page._progress.isHidden() is True
        assert page._open.isEnabled() is True
        assert page._status.text() == "This workbook is password protected."
    finally:
        page.deleteLater()


def test_failed_read_keeps_a_previously_loaded_valid_result(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()
        page._on_read_failed("This workbook could not be read.")
        qapp.processEvents()

        assert session.dataset is not None
        assert page._table.rowCount() == 5
    finally:
        page.deleteLater()


def test_read_operation_reports_a_user_facing_error_for_an_unsupported_file(qapp, tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("hello", encoding="utf-8")
    with pytest.raises(OfficeJobFailure, match="Unsupported file type"):
        _run_read(path)


def test_read_operation_returns_the_dataset(qapp, tmp_path: Path, monkeypatch) -> None:
    from app.hw_info import pages as P

    monkeypatch.setattr(P, "read_source", lambda _path: _dataset())

    dataset = _run_read(tmp_path / "source.xlsx")

    assert dataset.source_name == "workbook.xlsx"


# --- summary, table and filters -----------------------------------------------------------------------


def test_summary_counts_are_shown_for_the_loaded_dataset(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()

        cards = {}
        for card in page._facts_host.findChildren(QFrame, "infoCard"):
            caption, value = card.findChildren(QLabel)[:2]
            cards[caption.text()] = value.text()
        assert cards == {"Records": "5", "Complete": "3", "Missing S": "1", "Missing B": "1", "Conflicts": "1"}
    finally:
        page.deleteLater()


def test_table_shows_the_three_primary_fields_and_source_in_order(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()

        assert _headers(page._table) == ["Honda Part Number", "S Number", "B Number", "Market", "MP", "Source"]
        assert page._table.item(0, 0).text() == "37820-62X-MD10-M6"
        assert page._table.item(0, 1).text() == "0261S10A2Y"
        assert page._table.item(0, 2).text() == "0261B00CE7-00"
    finally:
        page.deleteLater()


def test_missing_values_are_shown_as_a_dash_and_never_inferred(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()

        page._search.setText("37820-62X-ME10-M6")
        qapp.processEvents()

        assert page._table.rowCount() == 1
        assert page._table.item(0, 1).text() == "-"
        assert page._table.item(0, 2).text() == "0261B00CE8-00"
    finally:
        page.deleteLater()


def test_conflicting_rows_are_visible_under_the_conflicts_filter(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()

        page._filter.setCurrentText("Conflicts")
        qapp.processEvents()

        assert page._table.rowCount() == 2
        assert {page._table.item(r, 0).text() for r in range(2)} == {"37820-6SA-T310-M6"}
    finally:
        page.deleteLater()


def test_search_matches_part_number_and_b_number(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()

        page._search.setText("0261B00CE8")
        qapp.processEvents()
        assert page._table.rowCount() == 1

        page._search.setText("no-such-value")
        qapp.processEvents()
        assert page._table.rowCount() == 0
    finally:
        page.deleteLater()


def test_source_filter_selects_excel_or_email_rows(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()

        page._filter.setCurrentText("Email")
        qapp.processEvents()
        assert page._table.rowCount() == 1
        assert page._table.item(0, 5).text() == "Email"

        page._filter.setCurrentText("Excel")
        qapp.processEvents()
        assert page._table.rowCount() == 4
    finally:
        page.deleteLater()


def test_showing_line_reports_filtered_of_total(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()

        page._filter.setCurrentText("Missing B")
        qapp.processEvents()

        assert page._showing.text() == "Showing 1 of 5 records"
    finally:
        page.deleteLater()


# --- copy actions ------------------------------------------------------------------------------------


def test_copy_s_numbers_uses_only_the_filtered_rows(qapp, monkeypatch) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()
        copied: list[str] = []
        monkeypatch.setattr(page, "_copy", copied.append)

        page._filter.setCurrentText("Missing B")
        qapp.processEvents()
        page._copy_s.click()

        # The Missing B row carries S 0261S10B6F; filtering must drop it from the copy.
        assert copied == ["0261S10B6F"]
        page._filter.setCurrentText("All records")
        qapp.processEvents()
        page._copy_s.click()
        assert "0261S10B6F" in copied[-1]
        assert copied[-1] != copied[0]
    finally:
        page.deleteLater()


def test_copy_table_writes_the_visible_rows_with_dashes_for_missing(qapp, monkeypatch) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(_dataset())
        qapp.processEvents()
        copied: list[str] = []
        monkeypatch.setattr(page, "_copy", copied.append)

        page._search.setText("37820-62X-ME10-M6")
        qapp.processEvents()
        page._copy_table.click()

        lines = copied[0].splitlines()
        assert len(lines) == 2
        assert lines[1].split("\t")[1] == "-"
    finally:
        page.deleteLater()


def test_copy_buttons_are_disabled_until_a_source_is_loaded(qapp) -> None:
    page = _page(qapp)
    try:
        assert page._copy_s.isEnabled() is False
        assert page._copy_b.isEnabled() is False
        assert page._copy_table.isEnabled() is False
    finally:
        page.deleteLater()
