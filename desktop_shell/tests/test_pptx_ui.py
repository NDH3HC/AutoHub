"""PPTX Handler UI tests: Overview, Suites, slide selector, Results, keyboard routing, and Privacy.

Uses real generated presentations and the real worker. Waits on conditions with a timeout instead of fixed sleeps.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from pptx import Presentation

from app.core.security.credential_backends import PPTX_ORDER_KEY, QSettingsOrderStore
from app.core.security.credential_store import PPTX_TARGET_PREFIX, ExcelPasswordCredentialStore
from app.settings.privacy.excel_password_manager import ExcelPasswordManager
from app.settings.privacy.privacy_page import POWERPOINT_CARD_TEXT, PrivacyPage
from app.testing.module import build_test_module
from app.testing.pptx_pages import PptxResultsPage, PptxSession, PptxSuitesPage
from app.testing.pptx_test_models import SlideOption


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _wait(qapp, predicate, timeout: float = 60.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def deck(tmp_path: Path) -> Path:
    presentation = Presentation()
    first = presentation.slides.add_slide(presentation.slide_layouts[1])
    first.shapes.title.text = "Cover"
    first.placeholders[1].text = "Welcome to the project"
    second = presentation.slides.add_slide(presentation.slide_layouts[5])
    second.shapes.title.text = "Project Overview"
    presentation.slides.add_slide(presentation.slide_layouts[5]).shapes.title.text = ""
    path = tmp_path / "report.pptx"
    presentation.save(str(path))
    return path


@pytest.fixture
def session() -> PptxSession:
    return PptxSession()


@pytest.fixture
def suites(qapp, session) -> PptxSuitesPage:
    page = PptxSuitesPage(session)
    page.show()
    return page


@pytest.fixture
def results(qapp, session) -> PptxResultsPage:
    page = PptxResultsPage(session)
    page.show()
    return page


def _slide_items(page: PptxSuitesPage) -> list[str]:
    return [page._slide.itemText(i) for i in range(page._slide.count())]


def _load(qapp, page: PptxSuitesPage, deck: Path) -> None:
    page._source = deck
    page._file_info.setText(deck.name)
    page._request_slides(deck)
    assert _wait(qapp, lambda: page._slide.count() > 1), "slide list did not load"


# --- Overview ----------------------------------------------------------------------

def test_overview_shows_excel_and_pptx_cards_with_open_suite(qapp) -> None:
    calls: list[tuple[str, str]] = []
    module = build_test_module(lambda module_key, key: calls.append((module_key, key)))
    overview = module.page_factory(module, next(e for e in module.navigation if e.key == "overview"))
    overview.show()
    titles = {label.text() for label in overview.findChildren(QLabel) if label.objectName() == "cardTitle"}
    assert {"Excel Handler", "PPTX Handler"} <= titles
    open_buttons = [b for b in overview.findChildren(QPushButton) if b.text() == "Open Suite"]
    assert len(open_buttons) == 2
    assert all(b.cursor().shape() == Qt.CursorShape.PointingHandCursor for b in open_buttons)
    open_buttons[1].click()
    assert calls == [("test", "suites")]


def test_open_pptx_suite_activates_pptx_page(qapp) -> None:
    module = build_test_module(lambda module_key, key: None)
    overview = module.page_factory(module, next(e for e in module.navigation if e.key == "overview"))
    suites_switcher = module.page_factory(module, next(e for e in module.navigation if e.key == "suites"))
    assert type(suites_switcher.current_page).__name__ == "SuitesPage"
    [b for b in overview.findChildren(QPushButton) if b.text() == "Open Suite"][1].click()
    assert type(suites_switcher.current_page).__name__ == "PptxSuitesPage"


# --- PPTX Suites controls ----------------------------------------------------------

def test_suite_has_engine_file_test_slide_output_and_run_controls(suites) -> None:
    assert suites._select.text() == "Select PowerPoint file..."
    engines = [suites._engine.itemText(i) for i in range(suites._engine.count())]
    assert engines == ["Auto", "python-pptx", "COM"]
    assert suites._engine.currentData() == "auto"
    assert suites._output_button.text() == "Browse..."
    assert suites._run_button.text() == "Run Tests"
    assert suites._cancel_button.text() == "Cancel"


def test_default_tests_are_basic_read_only_and_writes_are_off(suites) -> None:
    default_on = {case_id for case_id, check in suites._checks.items() if check.isChecked()}
    assert default_on == {"pptx_open", "pptx_info", "pptx_list_slides", "pptx_titles", "pptx_text"}
    for write_id in ("pptx_replace_text", "pptx_add_slide", "pptx_save_as", "pptx_atomic_save", "pptx_backup"):
        assert suites._checks[write_id].isChecked() is False


def test_hidden_slide_control_is_disabled_with_clear_reason(suites) -> None:
    hidden = suites._hidden
    assert hidden.isEnabled() is False
    assert hidden.toolTip() == "Hidden-slide inclusion is not supported by the current PowerPoint export backend."


def test_run_is_disabled_until_a_presentation_is_selected(suites) -> None:
    assert suites._run_button.isEnabled() is False
    assert suites._run_button.toolTip() == "Select a presentation first."


# --- Slide selector -------------------------------------------------------------------

def test_slide_list_populates_selector_with_real_titles(qapp, suites, deck) -> None:
    _load(qapp, suites, deck)
    assert _slide_items(suites) == ["(first slide)", "1 - Cover", "2 - Project Overview", "3 - (Untitled)"]
    assert suites._slide.currentData() is None


def test_slide_selector_stays_enabled_after_run(qapp, suites, session, deck) -> None:
    _load(qapp, suites, deck)
    suites._refresh()
    suites._start_run()
    assert _wait(qapp, lambda: session.last_summary is not None and suites._job is None)
    assert suites._slide.isEnabled() is True


def test_repeated_runs_do_not_duplicate_slides(qapp, suites, session, deck) -> None:
    _load(qapp, suites, deck)
    before = _slide_items(suites)
    for _ in range(2):
        suites._start_run()
        assert _wait(qapp, lambda: session.last_summary is not None and suites._job is None)
    assert _slide_items(suites) == before


def test_selected_slide_is_preserved_when_it_still_exists(qapp, suites, deck) -> None:
    _load(qapp, suites, deck)
    suites._slide.setCurrentIndex(suites._slide.findData(2))
    assert suites._slide.currentData() == 2
    same_slides = (
        SlideOption(1, "Cover"),
        SlideOption(2, "Project Overview"),
        SlideOption(3, ""),
    )
    suites._populate_slides(deck, same_slides)
    assert suites._slide.currentData() == 2
    assert suites._slide.itemText(suites._slide.currentIndex()) == "2 - Project Overview"


def test_changing_file_clears_old_slides(qapp, suites, deck, tmp_path) -> None:
    _load(qapp, suites, deck)
    assert len(_slide_items(suites)) > 1
    other = tmp_path / "other.pptx"
    other.write_bytes(deck.read_bytes())
    suites._populate_slides(None, ())
    assert _slide_items(suites) == ["(first slide)"]


def test_stale_slide_list_for_previous_file_is_ignored(qapp, suites, deck, tmp_path) -> None:
    other = tmp_path / "newer.pptx"
    other.write_bytes(deck.read_bytes())
    suites._source = other
    suites._populate_slides(deck, ((1, "Old file"),))
    assert "1 - Old file" not in _slide_items(suites)


# --- Run path, results, and keyboard -----------------------------------------------

def test_run_publishes_and_results_select_first_row(qapp, suites, results, session, deck) -> None:
    _load(qapp, suites, deck)
    suites._start_run()
    assert _wait(qapp, lambda: session.last_summary is not None and suites._job is None)
    assert results._rows.count() == len(session.last_summary.results)
    assert results._rows.currentRow() == 0
    assert results._details.text().splitlines()[0] == f"Test: {session.last_summary.results[0].name}"
    assert "Select a result to see details." not in results._details.text()


def test_clicking_and_keyboard_selection_update_details(qapp, suites, results, session, deck) -> None:
    _load(qapp, suites, deck)
    suites._start_run()
    assert _wait(qapp, lambda: session.last_summary is not None and suites._job is None)
    results._rows.setCurrentRow(1)
    assert results._details.text().splitlines()[0] == f"Test: {session.last_summary.results[1].name}"
    results._rows.setCurrentRow(0)
    assert results._details.text().splitlines()[0] == f"Test: {session.last_summary.results[0].name}"


def test_results_survive_leaving_and_returning(qapp, suites, results, session, deck) -> None:
    _load(qapp, suites, deck)
    suites._start_run()
    assert _wait(qapp, lambda: session.last_summary is not None and suites._job is None)
    rebuilt = PptxResultsPage(session)
    assert rebuilt._rows.count() == results._rows.count()
    assert rebuilt._rows.currentRow() == 0


def test_run_controls_are_restored_after_success(qapp, suites, session, deck) -> None:
    _load(qapp, suites, deck)
    suites._start_run()
    assert _wait(qapp, lambda: session.last_summary is not None and suites._job is None)
    assert suites._run_button.isEnabled() is True
    assert suites._cancel_button.isEnabled() is False
    assert suites._select.isEnabled() is True


def test_ctrl_enter_entry_point_is_ignored_while_busy(qapp, suites, deck) -> None:
    _load(qapp, suites, deck)
    suites._start_run()
    starts: list[bool] = []
    original = suites._start_run
    suites._start_run = lambda: starts.append(True) or original()  # type: ignore[method-assign]
    suites.run_selected()
    assert starts == [], "Ctrl+Enter must do nothing while a run is active"
    assert _wait(qapp, lambda: suites._job is None, timeout=60)


def test_esc_cancel_entry_point_only_acts_during_a_run(qapp, suites, deck) -> None:
    _load(qapp, suites, deck)
    suites.cancel_run()
    assert suites._progress_text.text() == "Idle."


# --- Privacy --------------------------------------------------------------------------

class _MemBackend:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def write(self, target: str, secret: str) -> None:
        self.data[target] = secret

    def read(self, target: str) -> str | None:
        return self.data.get(target)

    def delete(self, target: str) -> None:
        self.data.pop(target, None)


class _Settings:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    def value(self, key, default=None):  # noqa: ANN001, ANN201
        return self.values.get(key, default)

    def setValue(self, key, value) -> None:  # noqa: ANN001
        self.values[key] = value


@pytest.fixture
def stores():
    backend = _MemBackend()
    settings = _Settings()
    excel = ExcelPasswordCredentialStore(backend, QSettingsOrderStore(settings))
    powerpoint = ExcelPasswordCredentialStore(
        backend,
        QSettingsOrderStore(settings, order_key=PPTX_ORDER_KEY),
        target_prefix=PPTX_TARGET_PREFIX,
    )
    return excel, powerpoint


def test_privacy_shows_excel_and_powerpoint_cards(qapp, stores) -> None:
    excel, powerpoint = stores
    page = PrivacyPage(excel, powerpoint_store=powerpoint)
    page.show()
    titles = [label.text() for label in page.findChildren(QLabel) if label.objectName() == "settingsCardTitle"]
    assert titles == ["Excel workbook passwords", "PowerPoint presentation passwords"]
    assert len([b for b in page.findChildren(QPushButton) if b.text() == "Manage passwords"]) == 2


def test_powerpoint_password_rows_have_all_controls(qapp, stores) -> None:
    _excel, powerpoint = stores
    powerpoint.add_excel_password("first-secret")
    powerpoint.add_excel_password("second-secret")
    dialog = ExcelPasswordManager(powerpoint, text=POWERPOINT_CARD_TEXT.manager)
    dialog.show()
    assert dialog._text.title == "PowerPoint presentation passwords"
    title = dialog.findChild(QLabel, "passwordDialogTitle")
    assert title is not None and title.text() == "PowerPoint presentation passwords"
    assert len(dialog._rows) == 2
    row = dialog._rows[0]
    names = {button.objectName() for button in row.findChildren(QPushButton) if button.objectName()}
    assert {"passwordReveal", "passwordMoveUp", "passwordMoveDown", "passwordRemove"} <= names
    assert row.edit.accessibleName() == "PowerPoint presentation password"


def test_powerpoint_and_excel_credentials_stay_separate(qapp, stores) -> None:
    excel, powerpoint = stores
    excel.add_excel_password("excel-only")
    powerpoint.add_excel_password("pptx-only")
    assert len(excel.list_excel_passwords()) == 1
    assert len(powerpoint.list_excel_passwords()) == 1
    assert excel.list_excel_passwords() != powerpoint.list_excel_passwords()


def test_powerpoint_order_persists_and_move_down_works(qapp, stores) -> None:
    _excel, powerpoint = stores
    first = powerpoint.add_excel_password("alpha-value")
    second = powerpoint.add_excel_password("bravo-value")
    powerpoint.reorder_excel_passwords([second, first])
    assert powerpoint.list_excel_passwords() == [second, first]
    dialog = ExcelPasswordManager(powerpoint, text=POWERPOINT_CARD_TEXT.manager)
    dialog.show()
    dialog._move_down(dialog._rows[0])
    dialog._on_save()
    assert powerpoint.list_excel_passwords() == [first, second]


def test_add_password_then_save_persists_in_powerpoint_store_only(qapp, stores) -> None:
    excel, powerpoint = stores
    dialog = ExcelPasswordManager(powerpoint, text=POWERPOINT_CARD_TEXT.manager)
    dialog.show()
    dialog._add_row()
    dialog._rows[-1].edit.setText("added-value-1")
    dialog._on_save()
    assert len(powerpoint.list_excel_passwords()) == 1
    assert excel.list_excel_passwords() == []
