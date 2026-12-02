"""Query, filter, copy and page checks for the ECU Info module, run against the real sample workbooks.

The samples need the shared workbook password from ECU_INFO_SAMPLE_PASSWORD; without it the sample-backed tests
are skipped. The password is injected directly, so Windows Credential Manager is never touched. Nothing is printed.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QLabel, QLineEdit, QTableWidget

from app.core.ecu_info.errors import EcuInfoError

from app.core.ecu_info.query import COLUMNS, events, filter_rows, flatten, part_numbers, to_tsv
from app.core.ecu_info.reader import read_ecu_info_sheet
from app.ecu_info.pages import EcuInfoSession, OverviewPage, ResultsPage
from app.theme.manager import ThemeManager
from app.theme.tokens import DARK_TOKENS, LIGHT_TOKENS

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "EcuInfoSheet"
PASSWORD = os.environ.get("ECU_INFO_SAMPLE_PASSWORD", "")
SAMPLE = SAMPLES / "CR-GDI-HGMI01-SY007-0.xlsx"
SAMPLE_BAD = Path(__file__).resolve()  # a Python source file, not a workbook
EVENT = "Running Change for P0369"

requires_samples = pytest.mark.skipif(not PASSWORD, reason="set ECU_INFO_SAMPLE_PASSWORD to read the sample workbooks")


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


@pytest.fixture(params=[LIGHT_TOKENS, DARK_TOKENS], ids=["light", "dark"])
def themed(qapp: QApplication, request):  # noqa: ANN001, ANN201
    ThemeManager.apply(qapp, request.param.name)
    yield request.param
    ThemeManager.apply(qapp, DARK_TOKENS.name)


@pytest.fixture
def loaded_session() -> EcuInfoSession:
    if not PASSWORD or not SAMPLE.exists():
        pytest.skip("sample or ECU_INFO_SAMPLE_PASSWORD not available")
    session = EcuInfoSession()
    session.load(SAMPLE, (PASSWORD,))
    return session


# --- query layer (no Qt) -------------------------------------------------------------

@requires_samples
def test_flatten_yields_one_row_per_variant_in_sheet_order() -> None:
    sheet = read_ecu_info_sheet(SAMPLE, (PASSWORD,))
    rows = flatten(sheet)
    assert len(rows) == sheet.variant_count == 4
    assert [row.excel_row for row in rows] == [21, 22, 23, 24]
    assert all(row.event == EVENT for row in rows)


@requires_samples
def test_events_lists_each_event_once_in_order() -> None:
    sheet = read_ecu_info_sheet(SAMPLE, (PASSWORD,))
    assert events(sheet) == (EVENT,)


@requires_samples
def test_filter_by_event_keeps_only_that_event() -> None:
    rows = flatten(read_ecu_info_sheet(SAMPLE, (PASSWORD,)))
    assert filter_rows(rows, event=EVENT, query="") == rows
    assert filter_rows(rows, event="No such event", query="") == ()


@requires_samples
def test_search_matches_part_number_and_is_case_insensitive() -> None:
    rows = flatten(read_ecu_info_sheet(SAMPLE, (PASSWORD,)))
    hits = filter_rows(rows, event=None, query="37820-5bf-u140")
    assert [row.excel_row for row in hits] == [21]


@requires_samples
def test_search_requires_every_term_to_match() -> None:
    rows = flatten(read_ecu_info_sheet(SAMPLE, (PASSWORD,)))
    # "MP4" and "KU" both appear in row 21 only; the second term narrows the first.
    assert [row.excel_row for row in filter_rows(rows, event=None, query="MP4 KU")] == [21]
    assert filter_rows(rows, event=None, query="MP4 nonexistent-term") == ()


@requires_samples
def test_tsv_copy_has_header_and_one_line_per_variant() -> None:
    rows = flatten(read_ecu_info_sheet(SAMPLE, (PASSWORD,)))
    lines = to_tsv(rows).splitlines()
    assert lines[0] == "\t".join(COLUMNS)
    assert len(lines) == 1 + len(rows)
    assert lines[1].split("\t")[COLUMNS.index("Part number")] == "37820-5BF-U140-M6"


@requires_samples
def test_part_number_copy_is_unique_and_ordered() -> None:
    rows = flatten(read_ecu_info_sheet(SAMPLE, (PASSWORD,)))
    numbers = part_numbers(rows).splitlines()
    assert numbers[0] == "37820-5BF-U140-M6"
    assert len(numbers) == len(set(numbers)) == len(rows)


def test_filter_on_empty_rows_returns_empty() -> None:
    assert filter_rows((), event=None, query="anything") == ()


# --- module and pages (Qt) -----------------------------------------------------------

def test_ecu_info_is_a_test_navigation_entry_under_project_data() -> None:
    from app.testing.module import build_test_module

    module = build_test_module(lambda _module, _entry: None)
    assert [entry.key for entry in module.navigation] == ["overview", "ecu_info", "system_matrix", "hw_info", "kom_info", "mastersheet"]
    ecu = next(entry for entry in module.navigation if entry.key == "ecu_info")
    assert ecu.label == "ECU Info"
    assert ecu.group == "Project Data"


def test_overview_without_a_file_shows_the_prompt(qapp, themed) -> None:
    page = OverviewPage(EcuInfoSession())
    page.resize(900, 600)
    page.show()
    qapp.processEvents()
    try:
        assert "No CR workbook loaded" in page._status.text()
        assert page._open.objectName() == "primaryButton"
        assert page._open.isVisible()
        assert page._open.cursor().shape() == Qt.CursorShape.PointingHandCursor
    finally:
        page.close()
        page.deleteLater()


def test_overview_reports_password_requirement_without_a_password(qapp, themed) -> None:
    if not SAMPLE.exists():
        pytest.skip("sample not present")
    page = OverviewPage(EcuInfoSession())
    try:
        assert page.load(SAMPLE, ()) is False
        assert "password protected" in page._status.text()
    finally:
        page.deleteLater()


@requires_samples
def test_overview_shows_the_header_facts_after_load(qapp, themed) -> None:
    page = OverviewPage(EcuInfoSession())
    page.resize(900, 600)
    page.show()
    try:
        assert page.load(SAMPLE, (PASSWORD,)) is True
        qapp.processEvents()
        titles = {label.text() for label in page.findChildren(QLabel) if label.objectName() == "cardTitle"}
        assert {"19", "5BFW", "AP4T", "2", "4"} <= titles  # MY, project, engine, 2 ECU groups, 4 variants
        assert page._facts_host.isVisible()
    finally:
        page.close()
        page.deleteLater()


@requires_samples
def test_variants_page_shows_one_table_row_per_variant(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    page.resize(1100, 600)
    page.show()
    qapp.processEvents()
    try:
        table = page.findChild(QTableWidget, "resultRows")
        assert table.rowCount() == len(loaded_session.rows) == 4
        assert table.columnCount() == len(COLUMNS)
        assert table.item(0, COLUMNS.index("Part number")).text() == "37820-5BF-U140-M6"
        assert table.item(0, COLUMNS.index("Diagnosis ID")).text() == "30-19-05-00-00"
    finally:
        page.close()
        page.deleteLater()


@requires_samples
def test_search_box_narrows_the_table(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    page.show()
    qapp.processEvents()
    try:
        search = page.findChild(QLineEdit, "settingsSearch")
        table = page.findChild(QTableWidget, "resultRows")
        search.setText("50-19-05-00-12")
        qapp.processEvents()
        assert table.rowCount() == 1
        assert table.item(0, COLUMNS.index("Excel row")).text() == "23"
    finally:
        page.close()
        page.deleteLater()


@requires_samples
def test_global_shell_search_also_narrows_the_table(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    page.show()
    qapp.processEvents()
    try:
        page.set_search_query("MP6")
        qapp.processEvents()
        assert page.findChild(QTableWidget, "resultRows").rowCount() == 2
    finally:
        page.close()
        page.deleteLater()


@requires_samples
def test_event_filter_combo_lists_each_event(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    try:
        combo = page.findChild(QComboBox, "themeSelector")
        items = [combo.itemText(i) for i in range(combo.count())]
        assert items == ["All events", EVENT]
    finally:
        page.close()
        page.deleteLater()


@requires_samples
def test_empty_result_shows_the_empty_message(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    page.show()
    qapp.processEvents()
    try:
        page.set_search_query("zz-no-such-text")
        qapp.processEvents()
        assert page._empty.isVisible()
        assert not page.findChild(QTableWidget, "resultRows").isVisible()
    finally:
        page.close()
        page.deleteLater()


@requires_samples
def test_copy_table_puts_tsv_on_clipboard(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    try:
        page._copy_visible_table()
        assert QGuiApplication.clipboard().text() == to_tsv(loaded_session.rows)
    finally:
        page.deleteLater()


@requires_samples
def test_copy_part_numbers_puts_unique_numbers_on_clipboard(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    try:
        page._copy_visible_part_numbers()
        assert QGuiApplication.clipboard().text() == part_numbers(loaded_session.rows)
    finally:
        page.deleteLater()


@requires_samples
def test_loading_on_overview_refreshes_the_variants_page(qapp, themed) -> None:
    session = EcuInfoSession()
    variants = ResultsPage(session, "Variants")
    overview = OverviewPage(session)
    try:
        assert variants.visible_rows() == ()
        overview.load(SAMPLE, (PASSWORD,))
        qapp.processEvents()
        assert len(variants.visible_rows()) == 4
    finally:
        variants.deleteLater()
        overview.deleteLater()


def test_pages_reuse_the_shared_teams_title_style(qapp, themed) -> None:
    page = ResultsPage(EcuInfoSession(), "Variants")
    try:
        assert page.findChild(QLabel, "pageTitle") is not None
        assert page.findChild(QLabel, "pageEyebrow") is not None
        assert page.findChild(QTableWidget, "resultRows") is not None
        assert f"QLabel#pageTitle {{ color: {themed.text_primary};" in qapp.styleSheet()
    finally:
        page.deleteLater()


@requires_samples
def test_attribute_panel_shows_group_values_for_the_selected_event(qapp, themed, loaded_session) -> None:
    page = ResultsPage(loaded_session, "Variants")
    page.show()
    qapp.processEvents()
    try:
        def grid_text() -> list[str]:
            return [label.text() for label in page._attributes.findChildren(QLabel)]

        assert "MP4" in grid_text() and "MP6" in grid_text()
        assert "ECU hard type" in grid_text() and "Mass Production" in grid_text()
        assert "CCP CAN1 or CCP CAN2" in grid_text() and "CAN1" in grid_text()
        combo = page.findChild(QComboBox, "themeSelector")
        combo.setCurrentIndex(combo.findText(EVENT))
        qapp.processEvents()
        assert "MP4" in grid_text()
    finally:
        page.close()
        page.deleteLater()


def test_results_table_is_styled_by_the_active_theme(qapp, themed) -> None:
    page = ResultsPage(EcuInfoSession(), "Variants")
    try:
        sheet = qapp.styleSheet()
        assert f"QTableWidget#resultRows {{ background: {themed.card_bg};" in sheet
        assert f"QTableWidget#resultRows QHeaderView::section {{ background: {themed.card_bg}; color: {themed.text_secondary};" in sheet
    finally:
        page.deleteLater()


def _wait_for_read(qapp, page) -> None:  # noqa: ANN001
    import time

    deadline = time.time() + 30
    while page.is_busy and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)


def test_reading_state_disables_open_and_shows_indeterminate_progress(qapp, themed, monkeypatch) -> None:
    from app.core.ecu_info import reader as reader_module
    from app.ecu_info import pages

    gate = {"released": False}

    def slow_read(path, candidates):  # noqa: ANN001, ANN202
        import time

        while not gate["released"]:
            time.sleep(0.005)
        raise EcuInfoError("released for test")

    monkeypatch.setattr(pages, "read_ecu_info_sheet", slow_read)
    monkeypatch.setattr(pages, "_saved_passwords", lambda: ())
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(SAMPLE_BAD), ""))
    page = OverviewPage(EcuInfoSession())
    page.show()
    try:
        page._choose_file()
        qapp.processEvents()
        assert page._progress.isVisible()
        assert (page._progress.minimum(), page._progress.maximum()) == (0, 0)
        assert page._open.isEnabled() is False
        assert "Reading CR workbook" in page._status.text()
        gate["released"] = True
        _wait_for_read(qapp, page)
        qapp.processEvents()
        assert page._progress.isVisible() is False
        assert page._open.isEnabled() is True
    finally:
        gate["released"] = True
        page.close()
        page.deleteLater()


def test_failed_read_clears_reading_state_and_keeps_the_error(qapp, themed, monkeypatch) -> None:
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(SAMPLE_BAD), ""))
    page = OverviewPage(EcuInfoSession())
    page.show()
    try:
        page._choose_file()
        _wait_for_read(qapp, page)
        qapp.processEvents()
        assert page._progress.isVisible() is False
        assert page._open.isEnabled() is True
        assert page._status.text() != "Reading CR workbook..."
    finally:
        page.close()
        page.deleteLater()


def test_second_open_is_ignored_while_a_read_is_running(qapp, themed, monkeypatch) -> None:
    from app.ecu_info import pages

    started = []

    def fake_read(path, candidates):  # noqa: ANN001, ANN202
        started.append(path)
        raise EcuInfoError("stop")

    monkeypatch.setattr(pages, "read_ecu_info_sheet", fake_read)
    monkeypatch.setattr(pages, "_saved_passwords", lambda: ())
    page = OverviewPage(EcuInfoSession())
    hold = threading.Event()
    try:
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(SAMPLE_BAD), ""))
        # A blocked job keeps the runner busy until the test releases it, so the second click is deterministic.
        page._runner.start(lambda ctx: hold.wait(30), stage="Reading CR workbook...", failure_message="x")
        page._choose_file()
        assert started == []
    finally:
        hold.set()
        page._runner.invalidate()
        page.deleteLater()
