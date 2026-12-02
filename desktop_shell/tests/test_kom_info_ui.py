"""KoM Info UI: navigation, loading state, summary values, section switching, tables, search, warnings, and failure retention.

Results are built from the real core types. No presentation file, password, or confidential content is used.
Background loads are driven through the worker's run() so no thread timing is involved.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.core.kom.document import SectionOutcome, assemble_encrypted, assemble_readable
from app.core.kom.ems_components import EmsComponent, EmsTable
from app.core.kom.loader import KoMLoadResult
from app.core.kom.models import FieldConfidence, KoMFieldCandidate, SectionStatus, SectionType
from app.core.kom.overview import OverviewCandidate, Tier, build_overview
from app.core.kom.scope_section import ScopeResult
from app.core.pptx.pptx_detailed_models import SourceRef
from app.kom_info import pages as P
from app.jobs.office_job import OfficeJobContext, OfficeJobFailure
from app.kom_info.pages import KoMInfoPage, KoMInfoSession, _read_operation


def _run_read(path: Path):  # noqa: ANN202
    """Run the read operation inline with a context that never cancels; returns the value or raises."""
    import threading

    return _read_operation(path)(OfficeJobContext(threading.Event(), lambda _text: None))
from app.testing.module import build_test_module


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


def _scope_result(displacement_conflict: bool) -> ScopeResult:
    source = SourceRef(slide_number=5, shape_name="body", shape_id=1)
    candidates = [
        KoMFieldCandidate("project_name", "6SAA-MMC", "6SAA-MMC", source, "token", FieldConfidence.HIGH),
        KoMFieldCandidate("model_year", "28MY", 2028, source, "MY", FieldConfidence.EXPLICIT),
        KoMFieldCandidate("cylinder_count", "4-cylinder", 4, source, "cyl", FieldConfidence.EXPLICIT),
        KoMFieldCandidate("displacement", "1.2L", 1.2, source, "unit", FieldConfidence.EXPLICIT),
    ]
    if displacement_conflict:
        candidates.append(KoMFieldCandidate("displacement", "12L", 12.0, source, "unit", FieldConfidence.EXPLICIT))
    return ScopeResult(status=SectionStatus.PARTIALLY_PARSED, candidates=tuple(candidates), unresolved=("market",))


def _result(name: str = "kom.pptx", *, conflict: bool = False, ems: bool = True) -> KoMLoadResult:
    scope = _scope_result(conflict)
    scope_overview = (
        OverviewCandidate("project", "6SAA-MMC", "6SAA-MMC", Tier.SCOPE_EXPLICIT, 5, "Scope", FieldConfidence.HIGH),
        OverviewCandidate("model_year", "28MY", 2028, Tier.SCOPE_EXPLICIT, 5, "Scope", FieldConfidence.EXPLICIT),
        OverviewCandidate("cylinders", "4-cylinder", 4, Tier.SCOPE_EXPLICIT, 5, "Scope", FieldConfidence.EXPLICIT),
        OverviewCandidate("displacement", "1.2L", 1.2, Tier.SCOPE_EXPLICIT, 5, "Scope", FieldConfidence.EXPLICIT),
    )
    if conflict:
        scope_overview = scope_overview + (
            OverviewCandidate("displacement", "12L", 12.0, Tier.SCOPE_EXPLICIT, 5, "Scope", FieldConfidence.EXPLICIT),
        )
    overview = build_overview(scope_overview)
    ems_tables = ()
    if ems:
        component = EmsComponent(
            slide_number=43,
            source_shape="table",
            source_row=1,
            sequence_number="1",
            component_name=None,
            supplier=None,
            part_name="ELECTRONIC CONTROL UNIT",
            part_number="37820-6SAA-****-M6",
            part_type=None,
            remarks=None,
            raw_row=("1", "ELECTRONIC CONTROL UNIT", "37820-6SAA-****-M6", ""),
        )
        ems_tables = (
            EmsTable(
                slide_number=43,
                source_shape="table",
                layout="PART_LIST",
                headers=("#", "Part Name", "Part No.", "Type"),
                present_fields=("part_name", "part_number", "sequence_number"),
                components=(component,),
            ),
        )
    ems_outcome = (
        SectionOutcome(SectionType.EMS_COMPONENTS, SectionStatus.PARSED, (43,))
        if ems
        else SectionOutcome(SectionType.EMS_COMPONENTS, SectionStatus.NOT_FOUND, message="Section not found in this KoM layout")
    )
    document = assemble_readable(
        name,
        {
            SectionType.SCOPE: SectionOutcome(SectionType.SCOPE, SectionStatus.PARTIALLY_PARSED, (5,)),
            SectionType.EMS_COMPONENTS: ems_outcome,
        },
    )
    return KoMLoadResult(document=document, scope=scope, ems=ems_tables, overview=overview, source_name=name)


def _encrypted_result(name: str = "6SAA.pptx") -> KoMLoadResult:
    return KoMLoadResult(document=assemble_encrypted(name), source_name=name)


def _page(qapp) -> tuple[KoMInfoSession, KoMInfoPage]:
    session = KoMInfoSession()
    return session, KoMInfoPage(session)


def _summary_values(page: KoMInfoPage) -> dict[str, str]:
    from PySide6.QtWidgets import QLabel

    values: dict[str, str] = {}
    for i in range(page._facts.count()):
        widget = page._facts.itemAt(i).widget()
        if widget is None:
            continue
        labels = widget.findChildren(QLabel)
        if len(labels) == 2:
            values[labels[0].text()] = labels[1].text()
    return values


# --- navigation -----------------------------------------------------------------------

def test_kom_info_is_the_last_view_under_test(qapp) -> None:
    module = build_test_module(lambda _module, _entry: None)
    keys = [entry.key for entry in module.navigation]
    assert keys.index("kom_info") + 1 == keys.index("mastersheet")
    kom = next(entry for entry in module.navigation if entry.key == "kom_info")
    assert kom.label == "KoM Info"
    assert kom.group == "Project Data"


def test_kom_info_page_is_built_by_the_test_module_factory(qapp) -> None:
    module = build_test_module(lambda _module, _entry: None)
    entry = next(e for e in module.navigation if e.key == "kom_info")
    page = module.page_factory(module, entry)
    try:
        assert isinstance(page, KoMInfoPage)
    finally:
        page.deleteLater()


# --- loading state --------------------------------------------------------------------

def test_loading_shows_progress_and_disables_open_then_restores(qapp) -> None:
    _session, page = _page(qapp)
    try:
        page._on_read_started("Reading KoM presentation...")
        assert page._progress.isHidden() is False
        assert page._open.isEnabled() is False
        assert page._status.text() == "Reading KoM presentation..."

        page._on_read_failed("This KoM presentation could not be read.")
        page._on_read_finished_state()
        assert page._progress.isHidden() is True
        assert page._open.isEnabled() is True
    finally:
        page.deleteLater()


def test_read_operation_reports_a_concise_failure_for_an_unreadable_file(qapp, tmp_path: Path) -> None:
    path = tmp_path / "broken.pptx"
    path.write_bytes(b"not a presentation")
    with pytest.raises(Exception) as caught:
        _run_read(path)
    assert "Traceback" not in str(caught.value)


def test_read_operation_returns_the_loaded_result(qapp, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(P, "load_kom", lambda _path, progress=None: _result("kom.pptx"))
    result = _run_read(tmp_path / "kom.pptx")
    assert result.source_name == "kom.pptx"


# --- overview values ------------------------------------------------------------------

def test_summary_shows_resolved_values_and_dash_for_unresolved(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result())
        values = _summary_values(page)
        assert values["Project"] == "6SAA-MMC"
        assert values["MY"] == "2028"
        assert values["Market"] == "-"
        assert values["Displacement"] == "1.2"
        assert values["Cylinders"] == "4"
    finally:
        page.deleteLater()


def test_conflicting_displacement_shows_dash_not_a_guessed_value(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result(conflict=True))
        assert _summary_values(page)["Displacement"] == "-"
    finally:
        page.deleteLater()


def test_source_filename_is_shown(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result("62XS.pptx"))
        assert "62XS.pptx" in page._source.text()
    finally:
        page.deleteLater()


# --- sections and tables ----------------------------------------------------------------

def test_all_five_section_views_exist_in_order(qapp) -> None:
    _session, page = _page(qapp)
    try:
        titles = [page._tabs.tabText(i) for i in range(page._tabs.count())]
        assert titles == ["Scope", "Basic Specification", "Regulations & Hardware", "EMS Components", "Functions & ECU Variants"]
    finally:
        page.deleteLater()


def test_scope_tab_receives_the_parsed_candidates(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result())
        scope_view = page.section_view(SectionType.SCOPE)
        assert scope_view.tables, "scope table expected"
        assert scope_view.tables[0].rowCount() == 4
    finally:
        page.deleteLater()


def test_ems_table_shows_only_source_columns_and_no_sb_columns(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result())
        headers = [
            page.section_view(SectionType.EMS_COMPONENTS).tables[0].horizontalHeaderItem(i).text()
            for i in range(page.section_view(SectionType.EMS_COMPONENTS).tables[0].columnCount())
        ]
        assert "Part No." in headers and "Part Name" in headers
        assert not any("S Number" in h or "B Number" in h for h in headers)
        assert "Supplier" not in headers
    finally:
        page.deleteLater()


def test_section_without_data_shows_its_status_text_and_no_table(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result(ems=False))
        ems_view = page.section_view(SectionType.EMS_COMPONENTS)
        assert ems_view.tables == []
        assert ems_view._message.text()
    finally:
        page.deleteLater()


def test_encrypted_source_states_it_could_not_be_verified(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_encrypted_result())
        for section in (SectionType.SCOPE, SectionType.EMS_COMPONENTS):
            text = page.section_view(section)._message.text()
            assert "encrypted" in text.lower()
            assert "not found" not in text.lower()
    finally:
        page.deleteLater()


def test_partial_result_shows_warning_count_with_valid_content(qapp) -> None:
    session, page = _page(qapp)
    try:
        document = assemble_readable(
            "kom.pptx",
            {
                SectionType.SCOPE: SectionOutcome(
                    SectionType.SCOPE, SectionStatus.PARTIALLY_PARSED, (5,), warnings=("market not stated",)
                ),
            },
        )
        base = _result()
        partial = KoMLoadResult(document=document, scope=base.scope, ems=base.ems, overview=base.overview, source_name="kom.pptx")
        session.apply(partial)
        scope_view = page.section_view(SectionType.SCOPE)
        assert "1 warning" in scope_view._message.text()
        assert scope_view.tables[0].rowCount() == 4
    finally:
        page.deleteLater()


# --- search -----------------------------------------------------------------------------

def test_search_filters_rows_across_visible_tables(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result())
        scope_view = page.section_view(SectionType.SCOPE)
        before = scope_view.visible_row_count()
        page._search.setText("displacement")
        after = scope_view.visible_row_count()
        assert before == 4
        assert after == 1
    finally:
        page.deleteLater()


def test_search_matches_a_part_number_in_the_ems_table(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result())
        page._search.setText("37820-6SAA")
        assert page.section_view(SectionType.EMS_COMPONENTS).visible_row_count() == 1
        page._search.setText("no-such-part")
        assert page.section_view(SectionType.EMS_COMPONENTS).visible_row_count() == 0
    finally:
        page.deleteLater()


def test_clearing_search_restores_all_rows(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result())
        page._search.setText("zzz")
        page._search.setText("")
        assert page.section_view(SectionType.SCOPE).visible_row_count() == 4
    finally:
        page.deleteLater()


# --- failure retention ------------------------------------------------------------------

def test_failed_load_keeps_the_previously_loaded_valid_result(qapp) -> None:
    session, page = _page(qapp)
    try:
        session.apply(_result("62XS.pptx"))
        page._on_read_failed("This KoM presentation could not be read.")
        assert session.result is not None
        assert session.result.source_name == "62XS.pptx"
        assert _summary_values(page)["Project"] == "6SAA-MMC"
        assert page.section_view(SectionType.SCOPE).tables[0].rowCount() == 4
    finally:
        page.deleteLater()


def test_failed_load_shows_a_concise_message(qapp) -> None:
    _session, page = _page(qapp)
    try:
        page._on_read_failed("This KoM presentation could not be read.")
        assert page._status.text() == "This KoM presentation could not be read."
        assert "Traceback" not in page._status.text()
    finally:
        page.deleteLater()
