"""Editor column display: all detected columns minus explicit exclusions, in source order, with edit rules unchanged."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.core.mastersheet import save_service as S
from app.core.mastersheet.models import RowType
from app.core.mastersheet.reader import read_master_sheet
from app.mastersheet.view_model import MasterSheetViewModel, header_text, is_editor_column
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS

HIDDEN_KEYS = ("|← past project reference", "general info|no.", "general info|requirement or implementation?")
SAMPLES = [SIX_SAY, SIX_TWO_XS]

PAST_REFERENCE_HEADER = "← Past project Reference"
NO_HEADER = "General info / No."
REQUIREMENT_HEADER = "General info / Requirement or Implementation?"
VISIBLE_BUSINESS_HEADERS = (
    "General info / Date",
    "General info / Project name",
    "General info / Project No",
    "General info / SOP",
    "General info / Customer Event Purpose",
    "General info / Webflow No. with Link",
    "General info / DWG NO. (I14229_numCompID_CA)",
    "General info / Bosch SW part No./Container No.",
    "General info / Variant info",
    "Web Flow Request Phase Review / [Before WebFlowCreation] Put Date and participants",
    "Web Flow Request Phase Review / [After WebFlowCreation] Put Date and participants",
    "Execution Phase Review / [Comparison Result]",
    "Execution Phase Review / [After ContainerCreation] Put Date and participants",
    "0. Create new Job / ECU Generation",
    "Brand",
)


def _open(source: Path, tmp_path: Path) -> MasterSheetViewModel:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    vm = MasterSheetViewModel()
    vm.attach(S.open_session(target))
    return vm


def _hidden_indexes(vm: MasterSheetViewModel) -> set[int]:
    return {c.index for c in vm.session.document.model.columns if c.key in HIDDEN_KEYS}


def _header_of(column) -> str:
    return header_text(column)


def _view_cells(vm: MasterSheetViewModel, header: str):
    position = vm.headers().index(header)
    return [view.cells[position] for view in vm.rows()]


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_all_detected_columns_minus_explicit_exclusions_are_shown(source, tmp_path):
    vm = _open(source, tmp_path)
    expected = [c for c in vm.session.document.model.columns if c.key not in HIDDEN_KEYS]
    assert len(vm.headers()) == len(expected)
    assert all(is_editor_column(c) for c in expected)
    assert not any(is_editor_column(c) for c in vm.session.document.model.columns if c.key in HIDDEN_KEYS)


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_explicitly_hidden_columns_are_not_shown(source, tmp_path):
    vm = _open(source, tmp_path)
    headers = vm.headers()
    for header in (PAST_REFERENCE_HEADER, NO_HEADER, REQUIREMENT_HEADER):
        assert header not in headers
    assert all(not h.endswith(" / No.") for h in headers)
    assert all("Past project Reference" not in h for h in headers)


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_business_columns_are_shown(source, tmp_path):
    vm = _open(source, tmp_path)
    headers = vm.headers()
    for header in VISIBLE_BUSINESS_HEADERS:
        assert header in headers, header


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_columns_follow_source_order(source, tmp_path):
    vm = _open(source, tmp_path)
    model_order = [c.index for c in vm.session.document.model.columns if c.key not in HIDDEN_KEYS]
    assert [c.index for c in vm.session.document.model.columns if is_editor_column(c)] == model_order
    assert [c.column for c in vm.rows()[0].cells] == model_order


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_generic_column_is_visible_but_read_only(source, tmp_path):
    vm = _open(source, tmp_path)
    generic = [c for c in vm.session.document.model.columns if not c.is_known and c.key not in HIDDEN_KEYS]
    if not generic:
        pytest.skip("no generic column in this sample")
    column = generic[0]
    cells = _view_cells(vm, _header_of(column))
    assert cells and not any(cell.editable for cell in cells)


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_formula_and_hyperlink_columns_are_visible_but_read_only(source, tmp_path):
    vm = _open(source, tmp_path)
    model = vm.session.document.model
    hidden = _hidden_indexes(vm)
    kinds = {}
    for row in model.rows:
        if row.row_type is not RowType.DATA:
            continue
        for cell in row.cells:
            if cell.column in hidden:
                continue
            if cell.formula and "formula" not in kinds:
                kinds["formula"] = cell.column
            if cell.hyperlink and "hyperlink" not in kinds:
                kinds["hyperlink"] = cell.column
    if not kinds:
        pytest.skip("no formula or hyperlink cell in this sample")
    for kind, index in kinds.items():
        header = _header_of(next(c for c in model.columns if c.index == index))
        assert header in vm.headers(), kind
        assert not any(cell.editable for cell in _view_cells(vm, header)), kind


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_entirely_empty_business_column_stays_visible(source, tmp_path):
    vm = _open(source, tmp_path)
    model = vm.session.document.model
    hidden = _hidden_indexes(vm)
    data_rows = [r for r in model.rows if r.row_type is RowType.DATA]
    empty = [
        c
        for c in model.columns
        if c.index not in hidden
        and all(cell.raw_value in (None, "") for r in data_rows for cell in r.cells if cell.column == c.index)
    ]
    if not empty:
        pytest.skip("no empty column in this sample")
    assert _header_of(empty[0]) in vm.headers()


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_only_req_records_are_displayed_one_row_per_record(source, tmp_path):
    vm = _open(source, tmp_path)
    model_rows = {r.row_number: r for r in vm.session.document.model.rows}
    shown = [view.row_number for view in vm.rows()]
    assert len(shown) == len(set(shown))
    assert all(model_rows[n].row_type is RowType.DATA for n in shown)
    assert len(shown) == len([r for r in model_rows.values() if r.row_type is RowType.DATA])


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_search_covers_visible_read_only_columns(source, tmp_path):
    vm = _open(source, tmp_path)
    editable_or_not = [(view.row_number, cell) for view in vm.rows() for cell in view.cells if cell.text.strip()]
    read_only = [(row, cell) for row, cell in editable_or_not if not cell.editable and len(cell.text.strip()) >= 4]
    if not read_only:
        pytest.skip("no read-only text cell in this sample")
    row, cell = read_only[0]
    matches = vm.matching_rows(cell.text.strip())
    assert matches is not None and row in matches


@pytest.mark.parametrize("source", SAMPLES, ids=lambda p: p.name)
def test_edit_keeps_original_coordinate_and_save_patches_only_it(source, tmp_path):
    vm = _open(source, tmp_path)
    before = {
        (r.row_number, c.column): c.raw_value for r in vm.session.document.model.rows for c in r.cells
    }
    target = None
    for view in vm.rows():
        for cell in view.cells:
            if cell.editable and vm.edit(view.row_number, cell.column, "COORD-CHECK").ok:
                target = (view.row_number, cell.column)
                break
        if target:
            break
    if target is None:
        pytest.skip("no editable cell accepts a value in this sample")

    assert [s.address for s in vm.session.document.dirty_cells] == [target]
    assert vm.save().ok

    reopened = read_master_sheet(vm.source_path).model
    after = {(r.row_number, c.column): c.raw_value for r in reopened.rows for c in r.cells}
    assert after[target] == "COORD-CHECK"
    changed = {k for k in before if before[k] != after.get(k)}
    assert changed == {target}
