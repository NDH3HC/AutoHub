"""HW Info UI checks for source warnings, password-protected sources, and failed loads.

Synthetic datasets only. The page is driven through its session and handlers, with no thread timing involved.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QFrame, QLabel

from app.core.hw_info.dataset import build_dataset
from app.core.hw_info.errors import PASSWORD_PROTECTED_MESSAGE
from app.core.hw_info.models import HwInfoRecord, HwInfoSourceType
from app.hw_info.pages import HwInfoPage, HwInfoSession


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _record(honda: str, s: str | None, b: str | None, *, location: str = "MP1", row: int = 18) -> HwInfoRecord:
    return HwInfoRecord(
        honda_part_number=honda,
        s_number=s,
        b_number=b,
        customer_part_number=None,
        market=None,
        mp=None,
        eu_mark=None,
        ss_id=None,
        remark=None,
        predecessor_s_number=None,
        predecessor_b_number=None,
        source_type=HwInfoSourceType.EXCEL,
        source_name="workbook.xlsx",
        source_location=location,
        source_row=row,
    )


def _card_values(page: HwInfoPage) -> dict[str, str]:
    cards = {}
    for card in page._facts_host.findChildren(QFrame, "infoCard"):
        caption, value = card.findChildren(QLabel)[:2]
        cards[caption.text()] = value.text()
    return cards


def test_summary_counts_reflect_the_data_sheet_only_after_instruction_exclusion(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        dataset = build_dataset(
            [
                _record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00"),
                _record("37820-62X-ME10-M6", "0261S10A2Z", "0261B00CE8-00", row=19),
            ],
            source_type=HwInfoSourceType.EXCEL,
            source_name="workbook.xlsx",
            warnings=["Excluded instruction sheet(s): MPx Instruction."],
        )
        session.apply(dataset)
        qapp.processEvents()

        assert _card_values(page) == {
            "Records": "2",
            "Complete": "2",
            "Missing S": "0",
            "Missing B": "0",
            "Conflicts": "0",
        }
    finally:
        page.deleteLater()


def test_warning_summary_is_a_short_count_with_details_in_the_tooltip(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        warnings = (
            "Excluded instruction sheet(s): MPx Instruction.",
            "Row 12: customer part number looks incomplete; kept as read.",
        )
        session.apply(
            build_dataset(
                [_record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00")],
                source_type=HwInfoSourceType.EXCEL,
                source_name="workbook.xlsx",
                warnings=list(warnings),
            )
        )
        qapp.processEvents()

        assert page._warnings.isHidden() is False
        assert page._warnings.text() == "2 source warnings"
        assert page._warnings.toolTip() == "\n".join(warnings)
    finally:
        page.deleteLater()


def test_table_stays_populated_when_warnings_are_non_fatal(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(
            build_dataset(
                [_record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00"), _record("37820-62X-ME10-M6", None, "0261B00CE8-00", row=19)],
                source_type=HwInfoSourceType.EXCEL,
                source_name="workbook.xlsx",
                warnings=["Row 19: S or B Number missing."],
            )
        )
        qapp.processEvents()

        assert page._table.rowCount() == 2
        assert page._warnings.text() == "1 source warning"
    finally:
        page.deleteLater()


def test_no_warning_line_is_shown_when_there_are_no_warnings(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(
            build_dataset(
                [_record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00")],
                source_type=HwInfoSourceType.EXCEL,
                source_name="workbook.xlsx",
                warnings=[],
            )
        )
        qapp.processEvents()

        assert page._warnings.isHidden()
    finally:
        page.deleteLater()


def test_password_protected_failure_shows_the_actionable_message(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        page._on_read_failed(PASSWORD_PROTECTED_MESSAGE)
        qapp.processEvents()

        assert page._status.text() == PASSWORD_PROTECTED_MESSAGE
        assert "password-protected" in page._status.text()
        assert "corrupt" not in page._status.text().lower()
    finally:
        page.deleteLater()


def test_failed_load_keeps_the_previously_loaded_result(qapp) -> None:
    session = HwInfoSession()
    page = HwInfoPage(session)
    try:
        session.apply(
            build_dataset(
                [_record("37820-62X-MD10-M6", "0261S10A2Y", "0261B00CE7-00")],
                source_type=HwInfoSourceType.EXCEL,
                source_name="good.xlsx",
                warnings=[],
            )
        )
        qapp.processEvents()

        page._on_read_failed(PASSWORD_PROTECTED_MESSAGE)
        qapp.processEvents()

        assert session.dataset is not None
        assert session.dataset.source_name == "good.xlsx"
        assert page._table.rowCount() == 1
        assert page._table.item(0, 1).text() == "0261S10A2Y"
    finally:
        page.deleteLater()
