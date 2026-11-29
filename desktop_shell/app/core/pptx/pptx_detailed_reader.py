"""Detailed slide reading for the python-pptx engine: text blocks, tables, merged cells, and group depth.

Only python-pptx objects are touched here; everything returned is a plain model from pptx_detailed_models.
"""

from __future__ import annotations

import re
from typing import Any

from pptx.enum.shapes import MSO_SHAPE_TYPE

from app.core.pptx.pptx_detailed_models import (
    DetailedCell,
    DetailedTableInfo,
    SlideElements,
    SourceRef,
    TextBlockInfo,
)

_WHITESPACE = re.compile(r"\s+")


def normalize_cell_text(raw: str) -> str:
    """Collapse line breaks and runs of whitespace; meaning-preserving, nothing else is changed."""
    return _WHITESPACE.sub(" ", raw.replace("\x0b", " ")).strip()


def _walk(shapes: Any, depth: int = 0):
    for shape in shapes:
        yield shape, depth
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(shape.shapes, depth + 1)


def _is_title_placeholder(shape: Any) -> bool:
    if not shape.is_placeholder:
        return False
    return str(getattr(shape.placeholder_format.type, "name", "")).upper() in {"TITLE", "CENTER_TITLE"}


def _text_blocks(slide_number: int, slide: Any) -> tuple[TextBlockInfo, ...]:
    blocks: list[TextBlockInfo] = []
    for shape, depth in _walk(slide.shapes):
        if getattr(shape, "has_table", False) and shape.has_table:
            continue
        if not shape.has_text_frame:
            continue
        raw = shape.text_frame.text
        if not raw.strip():
            continue
        blocks.append(
            TextBlockInfo(
                source=SourceRef(slide_number=slide_number, shape_name=str(shape.name), shape_id=int(shape.shape_id)),
                raw_text=raw,
                normalized_text=normalize_cell_text(raw),
                left=int(shape.left or 0),
                top=int(shape.top or 0),
                width=int(shape.width or 0),
                height=int(shape.height or 0),
                group_depth=depth,
                is_placeholder_title=_is_title_placeholder(shape),
            )
        )
    return tuple(blocks)


def _table(slide_number: int, shape: Any, depth: int) -> DetailedTableInfo:
    table = shape.table
    rows = len(table.rows)
    columns = len(table.columns)
    cells: list[DetailedCell] = []
    for r in range(rows):
        for c in range(columns):
            cell = table.cell(r, c)
            raw = cell.text
            origin_row, origin_column = r, c
            if cell.is_spanned:
                origin_row, origin_column = _span_origin(table, r, c)
            cells.append(
                DetailedCell(
                    row=r,
                    column=c,
                    raw_text=raw,
                    normalized_text=normalize_cell_text(raw),
                    is_merge_origin=bool(cell.is_merge_origin),
                    is_spanned=bool(cell.is_spanned),
                    row_span=int(cell.span_height or 1),
                    column_span=int(cell.span_width or 1),
                    origin_row=int(origin_row),
                    origin_column=int(origin_column),
                )
            )
    return DetailedTableInfo(
        source=SourceRef(slide_number=slide_number, shape_name=str(shape.name), shape_id=int(shape.shape_id)),
        rows=rows,
        columns=columns,
        left=int(shape.left or 0),
        top=int(shape.top or 0),
        width=int(shape.width or 0),
        height=int(shape.height or 0),
        group_depth=depth,
        cells=tuple(cells),
    )


def _span_origin(table: Any, row: int, column: int) -> tuple[int, int]:
    """Find the merge origin whose rectangle covers this spanned cell; a walk can stop on another merge."""
    rows, columns = len(table.rows), len(table.columns)
    for r0 in range(row, -1, -1):
        for c0 in range(column, -1, -1):
            origin = table.cell(r0, c0)
            if not origin.is_merge_origin:
                continue
            if r0 + int(origin.span_height or 1) > row and c0 + int(origin.span_width or 1) > column:
                if r0 < rows and c0 < columns:
                    return r0, c0
    return row, column


def read_slide_elements(slide_number: int, slide: Any) -> SlideElements:
    """Return every text block and table on one slide, including those inside groups."""
    tables: list[DetailedTableInfo] = []
    for shape, depth in _walk(slide.shapes):
        if getattr(shape, "has_table", False) and shape.has_table:
            tables.append(_table(slide_number, shape, depth))
    return SlideElements(
        slide_number=slide_number,
        text_blocks=_text_blocks(slide_number, slide),
        tables=tuple(tables),
    )
