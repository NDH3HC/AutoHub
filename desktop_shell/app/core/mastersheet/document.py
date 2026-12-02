"""Editable MasterSheet document state: typed original and current values, dirty cells, edit rules. No Qt, no XML.

Cells are addressed by their Excel coordinate (row, column). Filtering and sorting never change that address, so a
save always writes the cell the user edited. Every edit is validated here, not in the widget.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.mastersheet.detection import business_key
from app.core.mastersheet.models import (
    MasterSheetCell,
    MasterSheetColumn,
    MasterSheetModel,
    MasterSheetRecordGroup,
    MasterSheetRow,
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
    display: str = ""


@dataclass(slots=True)
class MasterSheetDocument:
    """The loaded MasterSheet plus its edit state. `model` is the verified reader output and is never mutated."""

    source_path: Path
    model: MasterSheetModel
    snapshot: WorkbookSnapshot
    cells: dict[CellAddress, CellState] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    _dirty: set[CellAddress] = field(default_factory=set, repr=False)
    _invalid: set[CellAddress] = field(default_factory=set, repr=False)
    _rows: dict[int, MasterSheetRow] | None = field(default=None, repr=False)
    _cells: dict[CellAddress, MasterSheetCell] | None = field(default=None, repr=False)
    _columns: dict[str, MasterSheetColumn] | None = field(default=None, repr=False)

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
        """Dirty states in O(dirty) time, read from the dirty-address index."""
        return tuple(self.cells[address] for address in self._dirty)

    @property
    def dirty_count(self) -> int:
        return len(self._dirty)

    @property
    def has_invalid(self) -> bool:
        return bool(self._invalid)

    @property
    def dirty_addresses(self) -> frozenset[CellAddress]:
        return frozenset(self._dirty)

    @property
    def is_dirty(self) -> bool:
        return bool(self._dirty)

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
            self._invalid.add(state.address)
            return EditResult(
                ok=False,
                coordinate=coordinate,
                attempted=value,
                error_code=normalized.error_code,
                reason=normalized.reason,
            )

        state.invalid = False
        state.error = ""
        self._invalid.discard(state.address)
        state.current_value = normalized.value
        state.dirty = not values_equal(state.original_value, normalized.value)
        self._track(state)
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
        self._invalid.discard(state.address)
        self._track(state)
        return EditResult(ok=True, coordinate=state.coordinate, changed=False)

    def mark_saved(
        self,
        snapshot: WorkbookSnapshot,
        saved_values: Mapping[CellAddress, Any],
    ) -> None:
        """Adopt the verified values of the saved cells. Cost is O(saved), not O(workbook).

        `saved_values` maps each saved address to its re-read (raw value, display text), built by the worker.
        """
        for address, (raw, display) in saved_values.items():
            state = self.cells.get(address)
            if state is None:
                continue
            state.original_value = raw
            state.current_value = raw
            state.display = display
            state.dirty = False
            state.invalid = False
            state.error = ""
            self._dirty.discard(address)
            self._invalid.discard(address)
        self.model = snapshot.model
        self.snapshot = snapshot
        self.source_path = snapshot.path
        self._rows = self._cells = self._columns = None

    def _track(self, state: CellState) -> None:
        if state.dirty:
            self._dirty.add(state.address)
        else:
            self._dirty.discard(state.address)

    def row(self, row_number: int) -> MasterSheetRow | None:
        self._lookup_indexes()
        return self._rows.get(row_number)

    def _lookup_indexes(self) -> None:
        """Build the row, cell and column lookups once per document. Read-only after that."""
        if self._rows is not None:
            return
        self._rows = {row.row_number: row for row in self.model.rows}
        self._cells = {(row.row_number, cell.column): cell for row in self.model.rows for cell in row.cells}
        self._columns = {column.key: column for column in self.model.columns}

    def _rejection(self, row: int, column: int) -> tuple[str, str] | None:
        """The first rule that forbids editing this address, or None when the cell is editable."""
        self._lookup_indexes()
        model_row = self._rows.get(row)
        if model_row is None:
            return ERR_NOT_FOUND, "This cell is not part of the MasterSheet table."
        if model_row.row_type in (RowType.HEADER, RowType.EMPTY):
            return ERR_ROW_NOT_EDITABLE, "This row is a header or empty row."
        if model_row.row_type in (RowType.TEMPLATE, RowType.EXAMPLE):
            return ERR_ROW_NOT_EDITABLE, "Template and example rows are read-only."
        if model_row.row_type in (RowType.IMPLEMENTATION, RowType.COMPARISON, RowType.UNKNOWN):
            return ERR_ROW_NOT_EDITABLE, "Only request (REQ) rows can be edited."
        cell = self._cells.get((row, column))
        if cell is None:
            return ERR_NOT_FOUND, "This cell is not part of the MasterSheet table."
        # Cell-specific reasons come first, so a formula or link is reported as such, not as a column rule.
        if cell.formula:
            return ERR_FORMULA, "Formula cells are read-only."
        if cell.hyperlink:
            return ERR_HYPERLINK, "Hyperlink cells are read-only."
        if cell.is_merged_continuation:
            return ERR_CONTINUATION, f"This cell is part of a merged range; edit {cell.merged_origin_coordinate} instead."
        column_meta = self._columns.get(cell.column_key)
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
        display=cell.display_value,
    )


def _coordinate(row: int, column: int) -> str:
    return f"{column_letter(column)}{row}"
