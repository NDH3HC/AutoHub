"""MasterSheet view-model: pure Python, no Qt. Turns an open session into display rows and routes edits and saves.

The page never touches the document or the file directly. Coordinates come from the model and never change with
search, so a filtered view still edits the right cell.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.mastersheet import save_service as S
from app.core.mastersheet.document import EditResult
from app.core.mastersheet.models import MasterSheetColumn, RowType

# IMPL, CMP and reference rows stay in the model; each is reached through its REQ record, not shown as a row.
EXCLUDED_ROW_TYPES = frozenset(
    {RowType.HEADER, RowType.EMPTY, RowType.TEMPLATE, RowType.EXAMPLE, RowType.IMPLEMENTATION, RowType.COMPARISON}
)

# Explicitly excluded columns; every other detected column is shown.
_HIDDEN_COLUMN_KEYS = frozenset(
    {"|← past project reference", "general info|no.", "general info|requirement or implementation?"}
)


@dataclass(frozen=True, slots=True)
class CellView:
    row: int
    column: int
    text: str
    editable: bool
    dirty: bool
    invalid: bool
    error: str


@dataclass(frozen=True, slots=True)
class RowView:
    row_number: int
    row_type: str
    cells: tuple[CellView, ...]


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def header_text(column: MasterSheetColumn) -> str:
    return f"{column.group_name} / {column.display_name}" if column.group_name else column.display_name


def is_editor_column(column: MasterSheetColumn) -> bool:
    return column.key not in _HIDDEN_COLUMN_KEYS


class MasterSheetViewModel:
    def __init__(self) -> None:
        self._session: S.MasterSheetSession | None = None

    # --- state --------------------------------------------------------------------

    @property
    def session(self) -> S.MasterSheetSession | None:
        return self._session

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    @property
    def source_name(self) -> str:
        return self._session.path.name if self._session is not None else ""

    @property
    def source_path(self) -> Path | None:
        return self._session.path if self._session is not None else None

    @property
    def dirty_count(self) -> int:
        return len(self._session.document.dirty_cells) if self._session is not None else 0

    @property
    def has_unsaved_changes(self) -> bool:
        return self.dirty_count > 0

    @property
    def has_invalid(self) -> bool:
        return self._session is not None and self._session.document.has_invalid

    def attach(self, session: S.MasterSheetSession | None) -> None:
        self._session = session

    # --- display ------------------------------------------------------------------

    @property
    def record_count(self) -> int:
        if self._session is None:
            return 0
        return sum(1 for row in self._session.document.model.rows if row.row_type not in EXCLUDED_ROW_TYPES)

    def cell_view(self, address: tuple[int, int]) -> CellView | None:
        """View of one editable cell, built without rendering the rest of the grid."""
        if self._session is None:
            return None
        state = self._session.document.state(address[0], address[1])
        if state is None:
            return None
        text = _text(state.current_value) if state.dirty or state.invalid else state.display
        return CellView(address[0], address[1], text, True, state.dirty, state.invalid, state.error)

    def _editor_columns(self) -> tuple[MasterSheetColumn, ...]:
        return tuple(column for column in self._session.document.model.columns if is_editor_column(column))

    def headers(self) -> tuple[str, ...]:
        if self._session is None:
            return ()
        return tuple(header_text(column) for column in self._editor_columns())

    def rows(self) -> tuple[RowView, ...]:
        if self._session is None:
            return ()
        document = self._session.document
        columns = self._editor_columns()
        views: list[RowView] = []
        for row in document.model.rows:
            if row.row_type in EXCLUDED_ROW_TYPES:
                continue
            by_column = {cell.column: cell for cell in row.cells}
            cells: list[CellView] = []
            for column in columns:
                cell = by_column.get(column.index)
                if cell is None:
                    cells.append(CellView(row.row_number, column.index, "", False, False, False, ""))
                    continue
                state = document.state(row.row_number, cell.column)
                if state is None:
                    cells.append(
                        CellView(row.row_number, cell.column, cell.display_value, False, False, False, "")
                    )
                else:
                    text = _text(state.current_value) if state.dirty or state.invalid else cell.display_value
                    cells.append(
                        CellView(
                            row.row_number,
                            cell.column,
                            text,
                            True,
                            state.dirty,
                            state.invalid,
                            state.error,
                        )
                    )
            views.append(RowView(row.row_number, row.row_type.value, tuple(cells)))
        return tuple(views)

    def row_matches(self, row_number: int, query: str) -> bool:
        """Whether one row's displayed text contains the query. Same rule as `matching_rows`, one row only."""
        needle = query.strip().casefold()
        if not needle or self._session is None:
            return True
        document = self._session.document
        model_row = document.row(row_number)
        if model_row is None:
            return False
        for cell in model_row.cells:
            state = document.state(row_number, cell.column)
            text = _text(state.current_value) if state and (state.dirty or state.invalid) else cell.display_value
            if needle in text.casefold():
                return True
        return False

    def matching_rows(self, query: str) -> frozenset[int] | None:
        """Row numbers whose displayed cell text contains the query, or None when the query is empty (show all)."""
        needle = query.strip().casefold()
        if not needle:
            return None
        return frozenset(
            row.row_number
            for row in self.rows()
            if any(needle in cell.text.casefold() for cell in row.cells)
        )

    # --- editing and saving --------------------------------------------------------

    def edit(self, row: int, column: int, text: str) -> EditResult:
        if self._session is None:
            return EditResult(ok=False, coordinate="", reason="No MasterSheet is open.")
        return self._session.document.edit(row, column, text)

    def discard_changes(self) -> None:
        if self._session is None:
            return
        for state in self._session.document.dirty_cells:
            self._session.document.revert(state.address[0], state.address[1])

    def save(self) -> S.SaveResult:
        return S.save(self._require())

    def save_as(self, destination: Path, *, allow_overwrite: bool = False) -> S.SaveResult:
        return S.save_as(self._require(), destination, allow_overwrite=allow_overwrite)

    def _require(self) -> S.MasterSheetSession:
        if self._session is None:
            raise RuntimeError("No MasterSheet is open.")
        return self._session
