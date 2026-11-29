"""Vehicle (Major) Functions and ECU variant overview: multi-row header matrix, raw and variant-oriented views.

Variant identity is the header path for a column: the header components from each header row, with merged values
inherited from their origin and never duplicated. Sub-labels can repeat across variant groups, so the normalized key
includes the source column whenever the path is not unique; repeated labels are never collapsed.
Cell values are kept exactly as written. Symbols such as X, O, -, or blank are not interpreted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.pptx.pptx_detailed_models import DetailedTableInfo

_TITLE_ALIASES = (
    "vehiclemajorfunctionsandecuvariantoverview",
    "ecuvariantoverview",
)
_TITLE_LENGTH_LIMIT = 90
# Upper bound on header rows; the real header height is detected per table, not assumed.
_MAX_HEADER_ROWS = 4
# A data cell is a short status marker; a header cell is a longer label. Sample-backed, not universal.
_MARKER_MAX_LENGTH = 3


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def is_functions_title(text: str) -> bool:
    if not text or len(text) > _TITLE_LENGTH_LIMIT:
        return False
    k = _key(text)
    return any(alias in k for alias in _TITLE_ALIASES)


@dataclass(frozen=True, slots=True)
class CellRef:
    slide_number: int
    row: int
    column: int


@dataclass(frozen=True, slots=True)
class FunctionCell:
    category: str
    function_name: str
    variant_key: str
    raw_value: str
    source_cell: CellRef


@dataclass(frozen=True, slots=True)
class EcuVariant:
    display_name: str
    normalized_key: str
    header_components: tuple[str, ...]
    source_column: int
    source_cells: tuple[CellRef, ...]


@dataclass(frozen=True, slots=True)
class VariantFunctionEntry:
    function_name: str
    category: str
    raw_value: str
    source_cell: CellRef


@dataclass(frozen=True, slots=True)
class FunctionsMatrix:
    slide_number: int
    shape_name: str
    variants: tuple[EcuVariant, ...]
    cells: tuple[FunctionCell, ...]
    variant_view: dict[str, tuple[VariantFunctionEntry, ...]] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


def _origin_text(table: DetailedTableInfo, r: int, c: int) -> tuple[str, tuple[int, int]]:
    cell = table.cell(r, c)
    if cell.is_spanned:
        origin = (cell.origin_row, cell.origin_column)
        return table.cell(*origin).normalized_text, origin
    return cell.normalized_text, (r, c)


def _is_marker(text: str) -> bool:
    return bool(text) and len(text) <= _MARKER_MAX_LENGTH and not re.search(r"[^\W\d_]{4,}", text)


def _is_data_row(table: DetailedTableInfo, r: int) -> bool:
    """A data row names a function in its own column-1 cell. A spanned cell is covered by a merge from above, so it
    is a header continuation, not a function, even though its origin text is non-empty."""
    cell = table.cell(r, 1)
    return not cell.is_spanned and bool(cell.normalized_text)


def _header_rows(table: DetailedTableInfo) -> int:
    """Number of leading header rows: the first row that names a function in column 1 starts the data."""
    for r in range(1, min(_MAX_HEADER_ROWS + 1, table.rows)):
        if _is_data_row(table, r):
            return r
    return min(_MAX_HEADER_ROWS, table.rows)


def _variant_columns(table: DetailedTableInfo, header_rows: int) -> list[int]:
    """Columns whose header cells originate outside the category and function columns.

    A merged label (for example 'Functions') can spill into the blank column next to it; such a column shares its
    origin with column 0 or 1 and is a label continuation, not a variant.
    """
    label_origins = set()
    for r in range(header_rows):
        for c in (0, 1):
            label_origins.add(_origin_text(table, r, c)[1])
    columns = []
    for c in range(2, table.columns):
        origins = {
            _origin_text(table, r, c)[1]
            for r in range(header_rows)
            if _origin_text(table, r, c)[0]
        }
        if not origins or origins & label_origins:
            continue
        columns.append(c)
    return columns


def _header_path(table: DetailedTableInfo, column: int, header_rows: int) -> tuple[str, ...]:
    """Header components for one column, top to bottom. A merged value is counted once per merge origin, so two
    different header cells that happen to share text remain two components."""
    parts: list[str] = []
    seen_origins: set[tuple[int, int]] = set()
    for r in range(header_rows):
        text, origin = _origin_text(table, r, column)
        if not text or origin in seen_origins:
            continue
        seen_origins.add(origin)
        parts.append(text)
    return tuple(parts)


def _category_for(table: DetailedTableInfo, r: int) -> str:
    text, _ = _origin_text(table, r, 0)
    return text


def normalize_functions(table: DetailedTableInfo) -> FunctionsMatrix:
    slide = table.source.slide_number
    shape = table.source.shape_name
    header_rows = _header_rows(table)
    columns = _variant_columns(table, header_rows)
    paths = {c: _header_path(table, c, header_rows) for c in columns}

    path_counts: dict[tuple[str, ...], int] = {}
    for path in paths.values():
        path_counts[path] = path_counts.get(path, 0) + 1

    variants: list[EcuVariant] = []
    keys: dict[int, str] = {}
    for c in columns:
        path = paths[c]
        display = " ".join(path) if path else f"column {c}"
        key = " | ".join(path) if path else f"column-{c}"
        if path_counts[path] > 1:
            key = f"{key} | col{c}"
        keys[c] = key
        cells = tuple(CellRef(slide, r, c) for r in range(header_rows))
        variants.append(EcuVariant(display, key, path, c, cells))

    cells: list[FunctionCell] = []
    for r in range(header_rows, table.rows):
        function_name, _ = _origin_text(table, r, 1)
        category = _category_for(table, r)
        if not function_name and not category:
            continue
        for c in columns:
            raw = table.cell(r, c).normalized_text
            cells.append(
                FunctionCell(
                    category=category,
                    function_name=function_name,
                    variant_key=keys[c],
                    raw_value=raw,
                    source_cell=CellRef(slide, r, c),
                )
            )

    view: dict[str, list[VariantFunctionEntry]] = {}
    for cell in cells:
        view.setdefault(cell.variant_key, []).append(
            VariantFunctionEntry(cell.function_name, cell.category, cell.raw_value, cell.source_cell)
        )

    return FunctionsMatrix(
        slide_number=slide,
        shape_name=shape,
        variants=tuple(variants),
        cells=tuple(cells),
        variant_view={k: tuple(v) for k, v in view.items()},
    )
