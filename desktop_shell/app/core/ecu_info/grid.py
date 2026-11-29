"""In-memory worksheet grid with merged-cell lookup, so readers find data by label rather than fixed cell."""

from __future__ import annotations

from typing import Any, Callable

MergeArea = tuple[int, int, int, int]


class SheetGrid:
    """Snapshot of a worksheet's used range, addressed by absolute 1-based row and column numbers."""

    def __init__(
        self,
        rows: list[list[Any]],
        first_row: int = 1,
        first_col: int = 1,
        merge_area: Callable[[int, int], MergeArea | None] | None = None,
    ) -> None:
        self._rows = rows
        self.first_row = first_row
        self.first_col = first_col
        self.last_row = first_row + len(rows) - 1
        self.last_col = first_col + max((len(row) for row in rows), default=0) - 1
        self._merge_area = merge_area

    def value(self, row: int, col: int) -> Any:
        r, c = row - self.first_row, col - self.first_col
        if 0 <= r < len(self._rows) and 0 <= c < len(self._rows[r]):
            return self._rows[r][c]
        return None

    def area(self, row: int, col: int) -> MergeArea:
        """(first_row, first_col, last_row, last_col) of the merged area holding the cell."""
        if self._merge_area is not None:
            area = self._merge_area(row, col)
            if area:
                return area
        return row, col, row, col

    def col_span(self, row: int, col: int) -> tuple[int, int]:
        _, first_col, _, last_col = self.area(row, col)
        return first_col, last_col

    def merged_value(self, row: int, col: int) -> Any:
        """Cell value, or the top-left value of the merged area the cell belongs to."""
        value = self.value(row, col)
        if value is None:
            first_row, first_col, _, _ = self.area(row, col)
            if (first_row, first_col) != (row, col):
                return self.value(first_row, first_col)
        return value

    @classmethod
    def from_openpyxl(cls, worksheet: Any) -> SheetGrid:
        areas: dict[tuple[int, int], MergeArea] = {}
        for merged in worksheet.merged_cells.ranges:
            area = (merged.min_row, merged.min_col, merged.max_row, merged.max_col)
            for row in range(merged.min_row, merged.max_row + 1):
                for col in range(merged.min_col, merged.max_col + 1):
                    areas[(row, col)] = area
        rows = [list(row) for row in worksheet.iter_rows(values_only=True)]
        return cls(rows, 1, 1, lambda row, col: areas.get((row, col)))
