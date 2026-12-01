"""Test module definition: Overview, Suites, Results, ECU Info. Each navigation entry is backed by a Qt page."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from app.ecu_info.pages import EcuInfoSession, OverviewPage as EcuInfoOverviewPage, ResultsPage as EcuInfoVariantsPage
from app.hw_info.pages import HwInfoPage, HwInfoSession
from app.kom_info.pages import KoMInfoPage, KoMInfoSession
from app.mastersheet.pages import MasterSheetPage
from app.mastersheet.view_model import MasterSheetViewModel
from app.models import ModuleDefinition, NavigationEntry
from app.system_matrix.pages import SystemMatrixPage, SystemMatrixSession
from app.testing.excel_pages import ExcelSession, build_test_pages
from app.testing.pptx_pages import PptxSession

NavigateFn = Callable[[str, str], None]


def _build_pptx_session() -> PptxSession:
    return PptxSession()


def _ecu_info_page(session: EcuInfoSession) -> QWidget:
    """ECU Info header above the Variants table, in one scroll area; both pages keep their own behavior."""
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    overview = EcuInfoOverviewPage(session)
    variants = EcuInfoVariantsPage(session, "Variants")
    layout.addWidget(overview)
    layout.addWidget(variants)
    layout.addStretch(1)

    scroll = QScrollArea()
    scroll.setObjectName("contentScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidget(body)
    page = QWidget()
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.addWidget(scroll)
    return page


def build_test_module(navigate: NavigateFn) -> ModuleDefinition:
    session = ExcelSession()
    pptx_session = _build_pptx_session()
    ecu_session = EcuInfoSession()
    system_matrix_session = SystemMatrixSession()
    hw_info_session = HwInfoSession()
    kom_info_session = KoMInfoSession()
    mastersheet_view_model = MasterSheetViewModel()

    def page_factory(module: ModuleDefinition, entry: NavigationEntry) -> QWidget:
        if entry.key == "ecu_info":
            return _ecu_info_page(ecu_session)
        if entry.key == "system_matrix":
            return SystemMatrixPage(system_matrix_session)
        if entry.key == "hw_info":
            return HwInfoPage(hw_info_session)
        if entry.key == "kom_info":
            return KoMInfoPage(kom_info_session)
        if entry.key == "mastersheet":
            return MasterSheetPage(mastersheet_view_model)
        return build_test_pages(module, entry, session, navigate, pptx_session)

    return ModuleDefinition(
        key="test",
        label="Test",
        icon="test",
        navigation=(
            NavigationEntry(key="overview", label="Overview", icon="test"),
            NavigationEntry(key="suites", label="Suites", icon="list"),
            NavigationEntry(key="results", label="Results", icon="chart"),
            NavigationEntry(key="ecu_info", label="ECU Info", icon="device"),
            NavigationEntry(key="system_matrix", label="System Matrix", icon="list"),
            NavigationEntry(key="hw_info", label="HW Info", icon="list"),
            NavigationEntry(key="kom_info", label="KoM Info", icon="list"),
            NavigationEntry(key="mastersheet", label="MasterSheet", icon="list"),
        ),
        page_factory=page_factory,
    )
