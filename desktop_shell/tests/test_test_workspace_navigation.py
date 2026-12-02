"""Test workspace: Overview plus Project Data navigation, Overview cards and status, and state kept across navigation."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QFrame, QLabel

from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.testing.excel_pages import OverviewPage, ProjectSessions, _project_status
from app.testing.module import build_test_module

EXPECTED_KEYS = ["overview", "ecu_info", "system_matrix", "hw_info", "kom_info", "mastersheet"]
PROJECT_DATA = ["ecu_info", "system_matrix", "hw_info", "kom_info", "mastersheet"]


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _module(navigate=None):
    return build_test_module(navigate or (lambda _m, _k: None))


def _entry(module, key):
    return next(e for e in module.navigation if e.key == key)


def _release(widget) -> None:
    ev = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.mouseReleaseEvent(ev)


def _nav_cards(overview: OverviewPage) -> dict[str, QFrame]:
    return {f.navigation_key: f for f in overview.findChildren(QFrame) if hasattr(f, "navigation_key")}


# --- structure ------------------------------------------------------------------------

def test_navigation_is_overview_then_project_data() -> None:
    module = _module()
    assert [e.key for e in module.navigation] == EXPECTED_KEYS
    groups = {e.key: e.group for e in module.navigation}
    assert groups["overview"] == ""
    assert all(groups[k] == "Project Data" for k in PROJECT_DATA)
    assert "Verification" not in groups.values()


def test_route_ids_and_labels_are_unchanged() -> None:
    module = _module()
    labels = {e.key: e.label for e in module.navigation}
    assert labels == {
        "overview": "Overview",
        "ecu_info": "ECU Info",
        "system_matrix": "System Matrix",
        "hw_info": "HW Info",
        "kom_info": "KoM Info",
        "mastersheet": "MasterSheet",
    }


def test_test_appears_exactly_once_in_the_app_bar(qapp) -> None:
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    registry.register(_module())
    window = MainWindow(registry)
    try:
        assert list(window.app_bar.module_keys()).count("test") == 1
        for child in PROJECT_DATA:
            assert child not in window.app_bar.module_keys()
    finally:
        window.close()
        window.deleteLater()


def test_group_labels_are_non_clickable_and_use_normal_cursor(qapp) -> None:
    from app.shell.navigation_panel import NavigationPanel

    panel = NavigationPanel()
    module = _module()
    panel.set_module(module, "overview")
    try:
        labels = [w for w in panel.findChildren(QLabel) if w.objectName() == "navGroupLabel"]
        assert [label.text() for label in labels] == ["PROJECT DATA"]
        for label in labels:
            assert label.cursor().shape() != Qt.CursorShape.PointingHandCursor
            assert label.focusPolicy() == Qt.FocusPolicy.NoFocus
            assert label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is False
            assert label.isEnabled()
    finally:
        panel.deleteLater()


# --- Overview -------------------------------------------------------------------------

def test_overview_has_one_card_per_project_data_page(qapp) -> None:
    module = _module()
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        cards = _nav_cards(overview)
        assert set(cards) == set(PROJECT_DATA)
    finally:
        overview.deleteLater()


def test_overview_cards_have_accessible_names_and_pointing_hand(qapp) -> None:
    module = _module()
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        for key, card in _nav_cards(overview).items():
            assert card.accessibleName().startswith("Open ")
            assert card.cursor().shape() == Qt.CursorShape.PointingHandCursor, key
    finally:
        overview.deleteLater()


def test_clicking_a_card_navigates_to_the_existing_route(qapp) -> None:
    calls: list[tuple[str, str]] = []
    module = _module(lambda mk, k: calls.append((mk, k)))
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        cards = _nav_cards(overview)
        _release(cards["ecu_info"])
        _release(cards["mastersheet"])
        assert calls == [("test", "ecu_info"), ("test", "mastersheet")]
    finally:
        overview.deleteLater()


def _place(qapp, page, width: int) -> None:
    from PySide6.QtCore import QSize

    page.resize(QSize(width, 900))
    page.show()
    qapp.processEvents()


def _nav_grid_columns(overview) -> int:
    from app.testing.excel_pages import SuiteCardGrid

    grids = overview.findChildren(SuiteCardGrid)
    return grids[0].columns


def test_wide_overview_uses_two_columns_for_project_data(qapp) -> None:
    module = _module()
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        _place(qapp, overview, 1600)
        assert _nav_grid_columns(overview) == 2
    finally:
        overview.deleteLater()


def test_narrow_overview_falls_back_to_one_column_without_clipping(qapp) -> None:
    module = _module()
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        _place(qapp, overview, 420)
        assert _nav_grid_columns(overview) == 1
        for card in _nav_cards(overview).values():
            assert card.geometry().right() < overview.width()
    finally:
        overview.deleteLater()


def test_status_reports_not_loaded_for_empty_sessions() -> None:
    rows = _project_status(
        ecu=_session_stub(sheet=None),
        system_matrix=_session_stub(workbook=None),
        hw_info=_session_stub(dataset=None),
        kom_info=_session_stub(result=None),
        mastersheet=_ms_stub(loaded=False, dirty=0),
    )
    assert dict(rows) == {
        "ECU Info": "Not loaded",
        "System Matrix": "Not loaded",
        "HW Info": "Not loaded",
        "KoM Info": "Not loaded",
        "MasterSheet": "Not loaded",
    }


def test_status_reports_loaded_and_modified_from_memory_only() -> None:
    rows = dict(
        _project_status(
            ecu=_session_stub(sheet=object()),
            system_matrix=_session_stub(workbook=object()),
            hw_info=_session_stub(dataset=object()),
            kom_info=_session_stub(result=object()),
            mastersheet=_ms_stub(loaded=True, dirty=3),
        )
    )
    assert rows["ECU Info"] == "Loaded"
    assert rows["System Matrix"] == "Loaded"
    assert rows["HW Info"] == "Loaded"
    assert rows["KoM Info"] == "Loaded"
    assert rows["MasterSheet"] == "Modified"


def test_second_office_job_is_refused_while_one_is_active(qapp) -> None:
    import threading

    from PySide6.QtCore import QObject

    from app.jobs.office_job import OfficeJobRunner

    owner = QObject()
    runner = OfficeJobRunner(owner)
    release = threading.Event()
    runs: list[int] = []

    def blocking(_ctx) -> None:
        runs.append(1)
        release.wait(5)

    try:
        assert runner.start(blocking, stage="Reading", failure_message="failed") is True
        assert runner.is_busy is True
        assert runner.start(blocking, stage="Reading", failure_message="failed") is False
        release.set()
        for _ in range(200):
            qapp.processEvents()
            if not runner.is_busy:
                break
            threading.Event().wait(0.01)
        assert runs == [1]
    finally:
        release.set()
        owner.deleteLater()
        qapp.processEvents()


def test_overview_status_refresh_never_starts_an_office_job(qapp, monkeypatch) -> None:
    import app.jobs.office_job as office_job

    started: list[str] = []
    monkeypatch.setattr(office_job.OfficeJobRunner, "start", lambda self, *a, **k: started.append("start") or False)
    module = _module()
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        overview.refresh_status()
        overview.showEvent(None)
        assert started == []
    finally:
        overview.deleteLater()


# --- state preserved across navigation -------------------------------------------------

def test_overview_card_and_secondary_navigation_open_the_same_page_instance(qapp) -> None:
    from app.shell.content_area import ContentArea

    module = _module()
    area = ContentArea()
    try:
        area.show_selection(module, _entry(module, "mastersheet"))
        first = area.current_page()
        area.show_selection(module, _entry(module, "overview"))
        area.show_selection(module, _entry(module, "mastersheet"))
        assert area.current_page() is first
    finally:
        area.deleteLater()


def test_project_sessions_hold_references_without_copying_state() -> None:
    ecu, sm, hw, kom = _session_stub(sheet=None), _session_stub(workbook=None), _session_stub(dataset=None), _session_stub(result=None)
    ms = _ms_stub(loaded=False, dirty=0)
    bundle = ProjectSessions(ecu=ecu, system_matrix=sm, hw_info=hw, kom_info=kom, mastersheet=ms)
    inputs = bundle.status_inputs()
    assert inputs["ecu"] is ecu and inputs["mastersheet"] is ms


def test_back_and_forward_keep_the_shell_history_contract(qapp) -> None:
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    registry.register(_module())
    window = MainWindow(registry)
    try:
        window.show_navigation("test", "ecu_info")
        window.show_navigation("test", "mastersheet")
        window.go_back()
        assert window._current_module_key == "test"
        assert window._navigation_keys["test"] == "ecu_info"
        window.go_forward()
        assert window._navigation_keys["test"] == "mastersheet"
    finally:
        window.close()
        window.deleteLater()


def test_overview_has_no_verification_or_handler_test_ui(qapp) -> None:
    from PySide6.QtWidgets import QPushButton

    module = _module()
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        assert [b for b in overview.findChildren(QPushButton) if b.text() == "Open Suite"] == []
        texts = {label.text() for label in overview.findChildren(QLabel)}
        assert "Verification" not in texts
        titles = {label.text() for label in overview.findChildren(QLabel) if label.objectName() == "cardTitle"}
        assert "Excel Handler" not in titles and "PPTX Handler" not in titles and "Results" not in titles
    finally:
        overview.deleteLater()


def test_overview_is_visible_and_has_no_workspace_heading(qapp) -> None:
    module = _module()
    overview = module.page_factory(module, _entry(module, "overview"))
    try:
        texts = {label.text() for label in overview.findChildren(QLabel)}
        assert "Overview" in texts
        assert "Workspace" not in texts and "WORKSPACE" not in texts
    finally:
        overview.deleteLater()


def test_project_data_route_ids_and_pages_are_unchanged(qapp) -> None:
    module = _module()
    for key in PROJECT_DATA:
        entry = _entry(module, key)
        assert entry.group == "Project Data"
        page = module.page_factory(module, entry)
        assert page is not None
        page.deleteLater()


# --- helpers --------------------------------------------------------------------------

class _Stub:
    def __init__(self, **values) -> None:
        for name, value in values.items():
            setattr(self, name, value)


def _session_stub(**values):
    return _Stub(**values)


def _ms_stub(*, loaded: bool, dirty: int):
    return _Stub(is_loaded=loaded, has_unsaved_changes=dirty > 0)
