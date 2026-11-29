"""Additive, detailed PowerPoint models with source provenance. The existing models in pptx_models are unchanged."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class SourceRef:
    """Where a value came from: one-based slide number, shape name, and optional table coordinates."""

    slide_number: int
    shape_name: str
    shape_id: int | None = None
    row: int | None = None
    column: int | None = None


@dataclass(frozen=True, slots=True)
class TextBlockInfo:
    """One text-bearing shape with its raw text and normalized text; groups are flattened with depth recorded."""

    source: SourceRef
    raw_text: str
    normalized_text: str
    left: int
    top: int
    width: int
    height: int
    group_depth: int
    is_placeholder_title: bool


@dataclass(frozen=True, slots=True)
class DetailedCell:
    """One table cell. Spanned cells keep their origin coordinates so merged values can be traced."""

    row: int
    column: int
    raw_text: str
    normalized_text: str
    is_merge_origin: bool
    is_spanned: bool
    row_span: int
    column_span: int
    origin_row: int
    origin_column: int


@dataclass(frozen=True, slots=True)
class DetailedTableInfo:
    """A table with every cell, its bounds, and its group depth; title association is left to section detection."""

    source: SourceRef
    rows: int
    columns: int
    left: int
    top: int
    width: int
    height: int
    group_depth: int
    cells: tuple[DetailedCell, ...] = field(default_factory=tuple)

    def cell(self, row: int, column: int) -> DetailedCell:
        return self.cells[row * self.columns + column]

    def merged_regions(self) -> tuple[DetailedCell, ...]:
        return tuple(cell for cell in self.cells if cell.is_merge_origin and (cell.row_span > 1 or cell.column_span > 1))


@dataclass(frozen=True, slots=True)
class SlideElements:
    """All text blocks and tables of one slide, in discovery order, without ranking or interpretation."""

    slide_number: int
    text_blocks: tuple[TextBlockInfo, ...]
    tables: tuple[DetailedTableInfo, ...]
