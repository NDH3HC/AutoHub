"""Verifies a written MasterSheet candidate before it may replace a file. No Qt, no writes.

The candidate is re-read with the same reader used at open. Every editable cell must hold the intended value (the
current value for edited cells, the original for the rest), and every model cell must otherwise match the original.
Row order, row types and column keys must not change.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from app.core.mastersheet.document import CellAddress, MasterSheetDocument
from app.core.mastersheet.reader import MasterSheetReadError, WorkbookSnapshot, read_master_sheet
from app.core.mastersheet.values import values_equal

ERR_VERIFY_READ = "VERIFY_READ_FAILED"
ERR_VERIFY_MISMATCH = "VERIFY_MISMATCH"


class OutputVerificationError(Exception):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass(frozen=True, slots=True)
class VerifiedOutput:
    snapshot: WorkbookSnapshot
    checked_cells: int
    patched_cells: int


def _cells_by_address(model) -> dict[CellAddress, object]:
    return {(cell.row, cell.column): cell for row in model.rows for cell in row.cells}


def verify_candidate(
    document: MasterSheetDocument,
    candidate: Path,
    patched: Iterable[CellAddress],
) -> VerifiedOutput:
    """Re-read `candidate` and check it against `document`. Raises OutputVerificationError on any mismatch."""
    try:
        snapshot = read_master_sheet(candidate)
    except MasterSheetReadError as error:
        raise OutputVerificationError(ERR_VERIFY_READ, "The written copy could not be read back.") from error

    original = document.model
    fresh = snapshot.model
    if fresh.sheet_name != original.sheet_name:
        raise OutputVerificationError(ERR_VERIFY_MISMATCH, "The written copy has a different sheet.")
    if [(r.row_number, r.row_type) for r in fresh.rows] != [(r.row_number, r.row_type) for r in original.rows]:
        raise OutputVerificationError(ERR_VERIFY_MISMATCH, "The written copy changed row order or row types.")
    if [c.key for c in fresh.columns] != [c.key for c in original.columns]:
        raise OutputVerificationError(ERR_VERIFY_MISMATCH, "The written copy changed the column layout.")

    patched_set = set(patched)
    fresh_cells = _cells_by_address(fresh)
    original_cells = _cells_by_address(original)
    if set(fresh_cells) != set(original_cells):
        raise OutputVerificationError(ERR_VERIFY_MISMATCH, "The written copy has a different set of cells.")

    checked = 0
    for address, original_cell in original_cells.items():
        state = document.cells.get(address)
        if address in patched_set and state is not None:
            expected = state.current_value
        else:
            expected = original_cell.raw_value
        if not values_equal(expected, fresh_cells[address].raw_value):
            raise OutputVerificationError(
                ERR_VERIFY_MISMATCH,
                f"Cell {original_cell.coordinate} in the written copy does not match the intended value.",
            )
        checked += 1

    return VerifiedOutput(snapshot=snapshot, checked_cells=checked, patched_cells=len(patched_set))
