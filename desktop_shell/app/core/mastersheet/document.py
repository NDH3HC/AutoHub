"""Editable MasterSheet document state: typed original and current values, dirty cells, edit rules. No Qt, no XML.

Cells are addressed by their Excel coordinate (row, column). Filtering and sorting never change that address, so a
save always writes the cell the user edited. Every edit is validated here, not in the widget.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.mastersheet.detection import business_key
from app.core.mastersheet.models import (
    MasterSheetCell,
    MasterSheetModel,
    MasterSheetRecordGroup,
    RowType,
    ValueType,
    column_letter,
)
from app.core.mastersheet.reader import WorkbookSnapshot
from app.core.mastersheet.values import normalize_edit, values_equal

CellAddress = tuple[int, int]

# Error codes returned by edit validation. The UI shows `reason`; `error_code` is for tests and logs.
ERR_NOT_FOUND = "CELL_NOT_FOUND"
ERR_ROW_NOT_EDITABLE = "ROW_NOT_EDITABLE"
ERR_FORMULA = "FORMULA_CELL"
ERR_HYPERLINK = "HYPERLINK_CELL"
ERR_GENERIC_COLUMN = "GENERIC_COLUMN"
ERR_NOT_EDITABLE = "NOT_EDITABLE"
ERR_CONTINUATION = "MERGED_CONTINUATION_READ_ONLY"


@dataclass(frozen=True, slots=True)
class EditResult:
    """Outcome of one edit: accepted or rejected, with the coordinate, the reason and the attempted value."""

    ok: bool
    coordinate: str
    attempted: Any = None
    error_code: str = ""
    reason: str = ""
    changed: bool = False  # the stored value differs from the original after this edit


@dataclass(slots=True)
class CellState:
    """The mutable part of one editable cell: its typed original, current value and dirty flag."""

    address: CellAddress
    coordinate: str
    column_key: str
    value_type: ValueType
    original_value: Any
    current_value: Any
    dirty: bool = False
    invalid: bool = False
    error: str = ""


@dataclass(slots=True)
class MasterSheetDocument:
    """The loaded MasterSheet plus its edit state. `model` is the verified reader output and is never mutated."""

    source_path: Path
    model: MasterSheetModel
    snapshot: WorkbookSnapshot
    cells: dict[CellAddress, CellState] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    @classmethod
    def from_snapshot(cls, snapshot: WorkbookSnapshot) -> MasterSheetDocument:
        document = cls(source_path=snapshot.path, model=snapshot.model, snapshot=snapshot)
        for row in snapshot.model.rows:
            for cell in row.cells:
                if cell.editable:
                    document.cells[(cell.row, cell.column)] = _state_for(cell)
        return document

    # --- state queries ------------------------------------------------------------

    @property
    def dirty_cells(self) -> tuple[CellState, ...]:
        return tuple(state for state in self.cells.values() if state.dirty)

    @property
    def is_dirty(self) -> bool:
        return any(state.dirty for state in self.cells.values())

    @property
    def record_groups(self) -> tuple[MasterSheetRecordGroup, ...]:
        return self.model.record_groups

    def state(self, row: int, column: int) -> CellState | None:
        return self.cells.get((row, column))

    def current(self, row: int, column: int) -> Any:
        state = self.state(row, column)
        return state.current_value if state is not None else None

    # --- editing ------------------------------------------------------------------

    def edit(self, row: int, column: int, value: Any) -> EditResult:
        """Validate and apply one edit. A rejected edit changes nothing and returns the reason."""
        coordinate = _coordinate(row, column)
        rejection = self._rejection(row, column)
        if rejection is not None:
            code, reason = rejection
            return EditResult(ok=False, coordinate=coordinate, attempted=value, error_code=code, reason=reason)

        state = self.cells[(row, column)]
        normalized = normalize_edit(value, state.value_type)
        if not normalized.ok:
            state.invalid = True
            state.error = normalized.reason
            return EditResult(
                ok=False,
                coordinate=coordinate,
                attempted=value,
                error_code=normalized.error_code,
                reason=normalized.reason,
            )

        state.invalid = False
        state.error = ""
        state.current_value = normalized.value
        state.dirty = not values_equal(state.original_value, normalized.value)
        return EditResult(ok=True, coordinate=coordinate, attempted=value, changed=state.dirty)

    def revert(self, row: int, column: int) -> EditResult:
        """Set a cell back to its original typed value and clear its dirty state."""
        state = self.cells.get((row, column))
        if state is None:
            return EditResult(ok=False, coordinate=_coordinate(row, column), error_code=ERR_NOT_EDITABLE,
                              reason="This cell cannot be edited.")
        state.current_value = state.original_value
        state.dirty = False
        state.invalid = False
        state.error = ""
        return EditResult(ok=True, coordinate=state.coordinate, changed=False)

    def mark_saved(self, snapshot: WorkbookSnapshot) -> None:
        """Adopt a re-read snapshot of the file just written: its typed values become the new originals.

        Call only after the written file has been verified. The cell layout must match the open document.
        """
        fresh_editable = {
            (cell.row, cell.column)
            for row in snapshot.model.rows
            for cell in row.cells
            if cell.editable
        }
        if fresh_editable != set(self.cells):
            raise ValueError("The saved file's editable layout does not match the open document.")
        for row in snapshot.model.rows:
            for cell in row.cells:
                state = self.cells.get((cell.row, cell.column))
                if state is None:
                    continue
                state.original_value = cell.raw_value
                state.current_value = cell.raw_value
                state.dirty = False
                state.invalid = False
                state.error = ""
        self.model = snapshot.model
        self.snapshot = snapshot
        self.source_path = snapshot.path

    def _rejection(self, row: int, column: int) -> tuple[str, str] | None:
        """The first rule that forbids editing this address, or None when the cell is editable."""
        model_row = next((r for r in self.model.rows if r.row_number == row), None)
        if model_row is None:
            return ERR_NOT_FOUND, "This cell is not part of the MasterSheet table."
        if model_row.row_type in (RowType.HEADER, RowType.EMPTY):
            return ERR_ROW_NOT_EDITABLE, "This row is a header or empty row."
        if model_row.row_type in (RowType.TEMPLATE, RowType.EXAMPLE):
            return ERR_ROW_NOT_EDITABLE, "Template and example rows are read-only."
        if model_row.row_type in (RowType.IMPLEMENTATION, RowType.COMPARISON, RowType.UNKNOWN):
            return ERR_ROW_NOT_EDITABLE, "Only request (REQ) rows can be edited."
        cell = next((c for c in model_row.cells if c.column == column), None)
        if cell is None:
            return ERR_NOT_FOUND, "This cell is not part of the MasterSheet table."
        # Cell-specific reasons come first, so a formula or link is reported as such, not as a column rule.
        if cell.formula:
            return ERR_FORMULA, "Formula cells are read-only."
        if cell.hyperlink:
            return ERR_HYPERLINK, "Hyperlink cells are read-only."
        if cell.is_merged_continuation:
            return ERR_CONTINUATION, f"This cell is part of a merged range; edit {cell.merged_origin_coordinate} instead."
        column_meta = self.model.column(cell.column_key)
        if column_meta is None or not column_meta.is_known or business_key(column_meta) is None:
            return ERR_GENERIC_COLUMN, "Unknown columns are read-only in this version."
        if not cell.editable:
            return ERR_NOT_EDITABLE, "This column is read-only."
        return None


def _state_for(cell: MasterSheetCell) -> CellState:
    original = cell.raw_value
    return CellState(
        address=(cell.row, cell.column),
        coordinate=cell.coordinate,
        column_key=cell.column_key,
        value_type=cell.value_type,
        original_value=original,
        current_value=original,
    )


def _coordinate(row: int, column: int) -> str:
    return f"{column_letter(column)}{row}"
