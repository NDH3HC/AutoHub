"""Round trips on real MasterSheet samples: edit, Save, reopen, and compare every cell with the original."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.core.mastersheet import save_service as S
from app.core.mastersheet.reader import read_master_sheet
from app.core.mastersheet.values import values_equal
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS, TEMPLATE

EDITS_PER_FILE = 3


def _cells(model) -> dict[tuple[int, int], object]:
    return {(c.row, c.column): c for row in model.rows for c in row.cells}


def _pick_edits(session: S.MasterSheetSession) -> list[tuple[tuple[int, int], object]]:
    """Find up to EDITS_PER_FILE cells the document accepts a new value for."""
    chosen: list[tuple[tuple[int, int], object]] = []
    for address in list(session.document.cells):
        if len(chosen) >= EDITS_PER_FILE:
            break
        for candidate in ("RT-ROUNDTRIP", 7):
            result = session.document.edit(address[0], address[1], candidate)
            if result.ok and result.changed:
                chosen.append((address, candidate))
                break
    return chosen


@pytest.mark.parametrize("sample", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_round_trip_preserves_untouched_cells_and_applies_edits(tmp_path: Path, sample: Path) -> None:
    if not sample.exists():
        pytest.skip(f"{sample.name} is not present")
    source = tmp_path / sample.name
    shutil.copyfile(sample, source)
    original = read_master_sheet(source)
    session = S.open_session(source)

    edits = _pick_edits(session)
    assert edits, "expected at least one editable cell to accept a new value"

    result = S.save(session)
    assert result.ok, result.reason
    assert result.saved_cells == len(edits)
    assert session.document.is_dirty is False

    reopened = read_master_sheet(source)
    before = _cells(original.model)
    after = _cells(reopened.model)

    assert set(before) == set(after), "the cell layout must not change"
    assert [r.row_type for r in original.model.rows] == [r.row_type for r in reopened.model.rows]
    assert [c.key for c in original.model.columns] == [c.key for c in reopened.model.columns]

    edited = {address: value for address, value in edits}
    for address, cell in after.items():
        if address in edited:
            assert values_equal(edited[address], cell.raw_value), f"edit at {address} not applied"
        else:
            assert values_equal(before[address].raw_value, cell.raw_value), f"untouched cell {address} changed"

    # Reopening through the service must also succeed and show the same content.
    again = S.open_session(source)
    assert again.document.is_dirty is False
    for address, value in edits:
        assert values_equal(value, _cells(again.document.model)[address].raw_value)


def test_template_is_read_only_and_accepts_no_edits(tmp_path: Path) -> None:
    if not TEMPLATE.exists():
        pytest.skip(f"{TEMPLATE.name} is not present")
    source = tmp_path / TEMPLATE.name
    shutil.copyfile(TEMPLATE, source)
    session = S.open_session(source)

    assert _pick_edits(session) == []
    assert session.document.is_dirty is False
    assert S.save(session).code == S.ERR_NOTHING_TO_SAVE
