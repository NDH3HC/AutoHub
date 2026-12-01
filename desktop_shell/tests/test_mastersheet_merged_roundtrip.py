"""Synthetic merged-continuation round trip: reject a continuation edit, save one valid edit, reopen and compare.

Uses only a generated workbook in tmp_path. No confidential sample is read or modified.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from app.core.mastersheet import document as D
from app.core.mastersheet import save_service as S
from app.core.mastersheet.document import MasterSheetDocument
from app.core.mastersheet.reader import read_master_sheet
from tests.test_mastersheet_merged import _all_cells, _synthetic_merged_workbook

ORIGIN = "F8"
CONTINUATION = "G8"
EDIT_VALUE = "RT-SYNTHETIC"
ALLOWED_CHANGED_PARTS = ("xl/sharedStrings.xml",)
SEED_CELL = "E8"  # "Project name" column in the synthetic REQ row


def _parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info.filename) for info in archive.infolist()}


def _cell_at(snapshot, coordinate: str):
    return next(c for c in _all_cells(snapshot) if c.coordinate == coordinate)


def _values(snapshot) -> list[object]:
    return [c.raw_value for c in _all_cells(snapshot) if c.raw_value not in (None, "")]


def _seed_editable_cell(path: Path) -> None:
    import openpyxl

    wb = openpyxl.load_workbook(path)
    wb.active[SEED_CELL] = "PROJECT-PLACEHOLDER"
    wb.save(path)
    wb.close()


def test_synthetic_merged_row_round_trip(tmp_path: Path) -> None:
    path = _synthetic_merged_workbook(tmp_path / "synthetic_merge.xlsx")
    _seed_editable_cell(path)
    before_parts = _parts(path)
    snapshot = read_master_sheet(path)

    origin = _cell_at(snapshot, ORIGIN)
    continuation = _cell_at(snapshot, CONTINUATION)
    assert origin.is_merged_origin and origin.merged_range == "F8:G8"
    assert origin.merged_origin_coordinate == ORIGIN
    assert continuation.is_merged_continuation and not continuation.editable
    assert continuation.merged_origin_coordinate == ORIGIN
    original_continuation_value = continuation.raw_value
    original_origin_value = origin.raw_value

    session = S.open_session(path)
    document = session.document

    rejected = document.edit(continuation.row, continuation.column, EDIT_VALUE)
    assert rejected.ok is False
    assert rejected.error_code == D.ERR_CONTINUATION == "MERGED_CONTINUATION_READ_ONLY"
    assert document.is_dirty is False

    accepted = None
    for cell in _all_cells(snapshot):
        if cell.coordinate != SEED_CELL:
            continue
        result = document.edit(cell.row, cell.column, EDIT_VALUE)
        if result.ok and result.changed:
            accepted = cell
            break
    assert accepted is not None, "the seeded \"Project name\" cell accepts a valid edit"
    assert document.is_dirty is True

    saved = S.save(session)
    assert saved.ok, saved.reason
    assert saved.saved_cells == 1

    after_parts = _parts(path)
    changed = {name for name in before_parts if before_parts[name] != after_parts.get(name)}
    assert set(before_parts) == set(after_parts), "no part may be added or removed"
    assert any(name.startswith("xl/worksheets/") for name in changed)
    assert all(name.startswith("xl/worksheets/") or name in ALLOWED_CHANGED_PARTS for name in changed)

    reopened = read_master_sheet(path)
    edited = _cell_at(reopened, accepted.coordinate)
    assert edited.raw_value == EDIT_VALUE

    merged_origin = _cell_at(reopened, ORIGIN)
    merged_continuation = _cell_at(reopened, CONTINUATION)
    assert merged_origin.merged_range == "F8:G8"
    assert merged_origin.is_merged_origin and merged_origin.merged_origin_coordinate == ORIGIN
    assert merged_origin.raw_value == original_origin_value
    assert merged_continuation.is_merged_continuation
    assert merged_continuation.merged_origin_coordinate == ORIGIN
    assert merged_continuation.raw_value == original_continuation_value

    reopened_values = _values(reopened)
    assert reopened_values.count(EDIT_VALUE) == 1, "the edit must appear exactly once"
