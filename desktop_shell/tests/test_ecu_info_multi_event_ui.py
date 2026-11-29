"""UI checks for multiple ECU Info events: the event filter, visible rows, details panel, search and copy.

Built on an in-memory session, so no workbook or password is needed.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.core.ecu_info.grid import SheetGrid
from app.core.ecu_info.parser import parse_factory_event
from app.core.ecu_info.query import COLUMNS, to_tsv
from app.ecu_info.pages import EcuInfoSession, ResultsPage

_HEADER = ["Event", "MP No.", "ECU hard type", "Destination", "ECU label", "Part No.", "Calibration ID", "Diagnosis ID"]


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _sheet():  # noqa: ANN202
    rows = [
        ["27.0MY", "MY", "62XS", "Project"],
        list(_HEADER),
        ["Setting of ECU delivery to Honda Factory"] + [None] * 7,
        ["DAN Dummy", "MP1", "Mass Production", "KU", "ECU-A", "37820-A-1", "CAL-1", "DIAG-1"],
        ["", "MP1", "", "KU", "ECU-A", "37820-A-2", "CAL-2", "DIAG-2"],
        [None] * 8,
        ["Setting of container HEX for reflash"] + [None] * 7,
        ["DAN Rewrite", "MP1", "Inactive", "KU", "ECU-B", "37820-B-1", "CAL-3", "DIAG-3"],
    ]
    return parse_factory_event(SheetGrid(rows, 1, 1), source_name="synthetic.xlsx")


@pytest.fixture
def page(qapp):  # noqa: ANN001, ANN201
    session = EcuInfoSession()
    session.apply(_sheet())
    results = ResultsPage(session, "Variants")
    yield results
    results.deleteLater()


def _select(page: ResultsPage, text: str) -> None:
    index = page._event.findText(text)
    assert index >= 0, f"event '{text}' is not in the filter"
    page._event.setCurrentIndex(index)


def test_event_filter_lists_all_events_then_each_event(page: ResultsPage) -> None:
    items = [page._event.itemText(i) for i in range(page._event.count())]
    assert items == ["All events", "DAN Dummy", "DAN Rewrite"]


def test_selecting_dan_dummy_shows_only_dan_dummy_records(page: ResultsPage) -> None:
    _select(page, "DAN Dummy")
    rows = page.visible_rows()
    assert {row.event for row in rows} == {"DAN Dummy"}
    assert len(rows) == 2


def test_selecting_dan_rewrite_shows_only_dan_rewrite_records(page: ResultsPage) -> None:
    _select(page, "DAN Rewrite")
    rows = page.visible_rows()
    assert {row.event for row in rows} == {"DAN Rewrite"}
    assert [row.part_number for row in rows] == ["37820-B-1"]


def test_all_events_shows_records_from_both_events(page: ResultsPage) -> None:
    _select(page, "All events")
    assert {row.event for row in page.visible_rows()} == {"DAN Dummy", "DAN Rewrite"}


def test_details_panel_follows_the_selected_event(page: ResultsPage) -> None:
    _select(page, "DAN Rewrite")
    groups = page._visible_groups()
    assert [group.event for group in groups] == ["DAN Rewrite"]
    assert groups[0].section_name == "Setting of container HEX for reflash"
    assert dict((a.label, a.value) for a in groups[0].attributes)["ECU hard type"] == "Inactive"


def test_details_panel_does_not_show_dan_dummy_after_dan_rewrite_is_selected(page: ResultsPage) -> None:
    _select(page, "DAN Dummy")
    _select(page, "DAN Rewrite")
    assert [group.event for group in page._visible_groups()] == ["DAN Rewrite"]


def test_all_events_details_show_both_events_without_hiding_either(page: ResultsPage) -> None:
    _select(page, "All events")
    assert [group.event for group in page._visible_groups()] == ["DAN Dummy", "DAN Rewrite"]


def test_search_works_after_event_filtering(page: ResultsPage) -> None:
    _select(page, "DAN Dummy")
    page.set_search_query("CAL-2")
    assert [row.part_number for row in page.visible_rows()] == ["37820-A-2"]
    _select(page, "DAN Rewrite")
    assert page.visible_rows() == ()


def test_copy_table_source_is_the_currently_filtered_rows(page: ResultsPage) -> None:
    _select(page, "DAN Rewrite")
    lines = to_tsv(page.visible_rows()).splitlines()
    assert lines[0].split("\t") == list(COLUMNS)
    assert len(lines) == 2
    assert lines[1].split("\t")[-1] == "8"


def test_switching_event_updates_record_count_and_summary(page: ResultsPage) -> None:
    _select(page, "DAN Dummy")
    assert "Showing 2 of 3 variants" in page._summary.text()
    _select(page, "DAN Rewrite")
    assert "Showing 1 of 3 variants" in page._summary.text()
