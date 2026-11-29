"""Reads a MasterSheet workbook into the typed model: sheet, headers, rows, cells, records. No Qt, no writes.

Orchestrates the existing parts: sheet alias detection, semantic header detection, row classification and record
grouping (detection.py). Cell metadata (formula, cached value, hyperlink, merged origin, number format) needs the
raw worksheet, so it is read here through openpyxl in read-only mode. The workbook file is never written.
"""

from __future__ import annotations

import datetime as _dt
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl

from app.core.ecu_info.grid import SheetGrid
from app.core.mastersheet.detection import (
    EDITABLE_KEYS,
    business_key,
    classify_rows,
    detect_layout,
    display_text,
    find_master_sheet,
    group_records,
)
from app.core.mastersheet.models import (
    MasterSheetCell,
    MasterSheetColumn,
    MasterSheetModel,
    MasterSheetRow,
    RowType,
    ValueType,
    WorkbookSummary,
    column_letter,
)

PLACEHOLDER_TEXTS = frozenset({"yyyy/mm/dd", "yyyymm/dd", "yyyy/mm"})


class MasterSheetReadError(Exception):
    """A workbook could not be read as a MasterSheet. The message is safe to show to the user."""


@dataclass(frozen=True, slots=True)
class WorkbookSnapshot:
    """The workbook read once: the model plus the metadata Save needs to detect an external change."""

    path: Path
    model: MasterSheetModel
    summary: WorkbookSummary
    file_size: int
    modified_ns: int


def _value_type(raw: Any, formula: str, number_format: str) -> ValueType:
    if formula:
        return ValueType.FORMULA
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return ValueType.BLANK
    if isinstance(raw, (_dt.datetime, _dt.date)):
        return ValueType.DATE
    if isinstance(raw, bool):
        return ValueType.OTHER
    if isinstance(raw, (int, float)):
        return ValueType.NUMBER
    return ValueType.TEXT


def _display(raw: Any, number_format: str) -> str:
    """Text shown to the user. Dates use their own format; the raw value keeps its real type."""
    if raw is None:
        return ""
    if isinstance(raw, _dt.datetime):
        return raw.strftime("%Y-%m-%d") if raw.time() == _dt.time(0, 0) else raw.strftime("%Y-%m-%d %H:%M")
    if isinstance(raw, _dt.date):
        return raw.strftime("%Y-%m-%d")
    if isinstance(raw, float) and raw.is_integer():
        return str(int(raw))
    return display_text(raw)


def _merged_areas(ws) -> dict[tuple[int, int], tuple[int, int, int, int]]:
    """Every merged cell -> its merged area (min_row, min_col, max_row, max_col), built once per sheet."""
    areas: dict[tuple[int, int], tuple[int, int, int, int]] = {}
    for merged in ws.merged_cells.ranges:
        area = (merged.min_row, merged.min_col, merged.max_row, merged.max_col)
        for row in range(merged.min_row, merged.max_row + 1):
            for col in range(merged.min_col, merged.max_col + 1):
                areas[(row, col)] = area
    return areas


def _coordinate_text(row: int, column: int) -> str:
    return f"{column_letter(column)}{row}"


def _range_text(area: tuple[int, int, int, int]) -> str:
    min_row, min_col, max_row, max_col = area
    return f"{_coordinate_text(min_row, min_col)}:{_coordinate_text(max_row, max_col)}"


def _merge_origins(areas: dict[tuple[int, int], tuple[int, int, int, int]]) -> dict[tuple[int, int], tuple[int, int]]:
    """Every merged cell -> the top-left origin of its merged range."""
    return {cell: (area[0], area[1]) for cell, area in areas.items()}


def _hyperlink_of(cell) -> str:
    link = cell.hyperlink
    if link is None:
        return ""
    return link.target or link.location or ""


def _editable(
    column: MasterSheetColumn,
    row_type: RowType,
    raw: Any,
    formula: str,
    hyperlink: str,
    is_origin: bool,
) -> bool:
    """A cell is editable only when it is a literal, typed-input, top-left origin in a real data row."""
    if row_type is not RowType.DATA:
        return False
    if not column.editable or business_key(column) not in EDITABLE_KEYS:
        return False
    if formula or hyperlink or not is_origin:
        return False
    return True


def read_master_sheet(path: str | Path) -> WorkbookSnapshot:
    """Read the MasterSheet of the workbook at `path`. Raises MasterSheetReadError with a user-facing message."""
    source = Path(path)
    if not source.exists():
        raise MasterSheetReadError("The MasterSheet workbook was not found.")
    stat = source.stat()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb_values = openpyxl.load_workbook(source, read_only=False, data_only=True)
            wb_formulas = openpyxl.load_workbook(source, read_only=False, data_only=False)
    except PermissionError as error:
        raise MasterSheetReadError("The MasterSheet workbook is locked. Close it in Excel and retry.") from error
    except Exception as error:  # noqa: BLE001 - any parse failure is reported, not hidden
        raise MasterSheetReadError("This file could not be read as an Excel workbook.") from error

    try:
        sheet_name = find_master_sheet(wb_values.sheetnames)
        if sheet_name is None:
            raise MasterSheetReadError("No MasterSheet worksheet was found in this workbook.")
        model = _build_model(wb_values[sheet_name], wb_formulas[sheet_name], sheet_name)
        summary = WorkbookSummary(
            source_name=source.name,
            sheet_names=tuple(wb_values.sheetnames),
            master_sheet_name=sheet_name,
            unsupported_parts=(),
        )
    except MasterSheetReadError:
        raise
    except Exception as error:  # noqa: BLE001
        raise MasterSheetReadError("The MasterSheet structure could not be detected.") from error
    finally:
        wb_values.close()
        wb_formulas.close()

    return WorkbookSnapshot(
        path=source,
        model=model,
        summary=summary,
        file_size=stat.st_size,
        modified_ns=stat.st_mtime_ns,
    )


def _build_model(ws_values, ws_formulas, sheet_name: str) -> MasterSheetModel:
    areas = _merged_areas(ws_values)
    values_grid = SheetGrid(
        [list(r) for r in ws_values.iter_rows(values_only=True)],
        1,
        1,
        lambda row, col: areas.get((row, col)),
    )
    try:
        layout = detect_layout(values_grid)
    except LookupError as error:
        raise MasterSheetReadError(str(error)) from error

    first_data_row = layout.leaf_row + 1
    last_row = max(values_grid.last_row, first_data_row)
    types = classify_rows(values_grid, layout, first_data_row, last_row)
    merged = _merged_areas(ws_formulas)
    origins = _merge_origins(merged)
    hidden_rows = {r for r, dim in ws_formulas.row_dimensions.items() if dim.hidden}
    columns_by_index = {c.index: c for c in layout.columns}

    rows: list[MasterSheetRow] = []
    for row in range(first_data_row, last_row + 1):
        row_type = types.get(row, RowType.EMPTY)
        cells: list[MasterSheetCell] = []
        for index, column in columns_by_index.items():
            raw_formula = ws_formulas.cell(row=row, column=index).value
            formula = raw_formula if isinstance(raw_formula, str) and raw_formula.startswith("=") else ""
            cell_ws = ws_values.cell(row=row, column=index)
            raw = cell_ws.value
            number_format = cell_ws.number_format or ""
            origin = origins.get((row, index), (row, index))
            is_origin = origin == (row, index)
            area = merged.get((row, index))
            merged_range = _range_text(area) if area else None
            origin_coordinate = _coordinate_text(origin[0], origin[1]) if area else None
            link = _hyperlink_of(ws_formulas.cell(row=row, column=index))
            text = _display(raw, number_format)
            # For a formula cell the data_only workbook holds the cached result; the formula text stays in `formula`.
            cached = raw if formula else None
            value_type = _value_type(raw, formula, number_format)
            if text.strip().casefold() in PLACEHOLDER_TEXTS:
                value_type = ValueType.TEXT
                editable_placeholder = True
            else:
                editable_placeholder = False
            editable = _editable(column, row_type, raw, formula, link, is_origin) and not editable_placeholder
            cells.append(
                MasterSheetCell(
                    row=row,
                    column=index,
                    column_key=column.key,
                    raw_value=None if formula else raw,
                    display_value=text,
                    formula=formula,
                    cached_value=cached,
                    hyperlink=link,
                    value_type=value_type,
                    number_format=number_format,
                    editable=editable,
                    merged_range=merged_range,
                    merged_origin_coordinate=origin_coordinate,
                    is_merged_origin=area is not None and is_origin,
                    is_merged_continuation=area is not None and not is_origin,
                )
            )
        rows.append(
            MasterSheetRow(
                row_number=row,
                row_type=row_type,
                hidden=row in hidden_rows,
                cells=tuple(cells),
            )
        )

    groups = group_records(values_grid, layout, types)
    return MasterSheetModel(
        sheet_name=sheet_name,
        header_rows=layout.header_rows,
        columns=layout.columns,
        rows=tuple(rows),
        first_data_row=first_data_row,
        last_row=last_row,
        record_groups=groups,
        warnings=(),
    )


