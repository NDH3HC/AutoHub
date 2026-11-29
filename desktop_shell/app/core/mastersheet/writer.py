"""Targeted MasterSheet worksheet patcher: validates the whole dirty set, then splices only the edited cell elements.

No Qt. The document is the authority for editability; this module adds the XML rules and never bypasses them.
Patching is text splicing on the original worksheet XML, so every byte outside the edited cells is preserved.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from app.core.mastersheet.document import CellState, MasterSheetDocument
from app.core.mastersheet.models import ValueType, column_letter

ERR_SET_INVALID = "CHANGE_SET_INVALID"
ERR_NOT_DIRTY = "NOT_DIRTY"
ERR_OUTSIDE_TABLE = "OUTSIDE_TABLE"
ERR_STALE_STATE = "STALE_STATE"
ERR_MISSING_ROW = "MISSING_ROW"
ERR_BAD_VALUE = "BAD_VALUE"
ERR_CELL_NOT_FOUND = "CELL_NOT_FOUND"
ERR_CELL_AMBIGUOUS = "CELL_AMBIGUOUS"

# Excel stores serial dates as days from the epoch; 1900 system counts 1900-02-29 that never existed.
_EPOCH_1900 = _dt.datetime(1899, 12, 30)
_EPOCH_1904 = _dt.datetime(1904, 1, 1)
# Dates before this are not reliably representable in the 1900 system (Excel's phantom 1900-02-29 shifts them).
_MIN_1900_DATE = _dt.datetime(1900, 3, 1)

_CELL_OPEN = r'<c\s+r="%s"(?P<attrs>[^>]*?)(?P<close>/>|>)'


@dataclass(frozen=True, slots=True)
class PatchIssue:
    coordinate: str
    error_code: str
    reason: str


@dataclass(frozen=True, slots=True)
class PatchPlan:
    """A validated set of edits, ready to splice. Built only when every dirty cell passes."""

    edits: tuple[CellState, ...]


@dataclass(frozen=True, slots=True)
class PatchResult:
    ok: bool
    worksheet_xml: str = ""
    issues: tuple[PatchIssue, ...] = ()
    patched_coordinates: tuple[str, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)


def validate_change_set(
    document: MasterSheetDocument, date1904: bool = False
) -> tuple[PatchPlan | None, tuple[PatchIssue, ...]]:
    """Check every dirty cell against the document rules. Returns a plan only when there are no issues."""
    issues: list[PatchIssue] = []
    dirty = document.dirty_cells
    if not dirty:
        return None, ()
    for state in dirty:
        issues.extend(_validate_cell(document, state, date1904))
    if issues:
        return None, tuple(issues)
    return PatchPlan(edits=dirty), ()


def _validate_cell(document: MasterSheetDocument, state: CellState, date1904: bool) -> list[PatchIssue]:
    coordinate = state.coordinate
    row, column = state.address
    stored = document.cells.get((row, column))
    if stored is None or stored is not state:
        return [PatchIssue(coordinate, ERR_STALE_STATE, "This edit does not belong to the loaded document.")]
    expected = f"{column_letter(column)}{row}"
    if expected != coordinate:
        return [PatchIssue(coordinate, ERR_STALE_STATE, "The cell coordinate does not match the loaded cell.")]
    if state.invalid:
        return [PatchIssue(coordinate, ERR_BAD_VALUE, state.error or "The value is invalid.")]
    if not state.dirty:
        return [PatchIssue(coordinate, ERR_NOT_DIRTY, "The cell is not marked as changed.")]
    rejection = document._rejection(row, column)
    if rejection is not None:
        code, reason = rejection
        return [PatchIssue(coordinate, code, reason)]
    if state.value_type not in (ValueType.TEXT, ValueType.NUMBER, ValueType.DATE, ValueType.BLANK):
        return [PatchIssue(coordinate, "UNSUPPORTED_TYPE", "This cell type cannot be written.")]
    issue = _check_value(coordinate, state, date1904)
    return [issue] if issue is not None else []


def _check_value(coordinate: str, state: CellState, date1904: bool = False) -> PatchIssue | None:
    value = state.current_value
    if value is None:
        return None
    if state.value_type is ValueType.NUMBER:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return PatchIssue(coordinate, ERR_BAD_VALUE, "A number is required.")
        if isinstance(value, float) and not math.isfinite(value):
            return PatchIssue(coordinate, ERR_BAD_VALUE, "NaN and infinity cannot be written.")
        return None
    if state.value_type is ValueType.DATE:
        if not isinstance(value, _dt.datetime):
            return PatchIssue(coordinate, ERR_BAD_VALUE, "A true date is required.")
        if not date1904 and value < _MIN_1900_DATE:
            return PatchIssue(coordinate, ERR_BAD_VALUE, "Dates before 1900-03-01 are not supported.")
        return None
    if state.value_type in (ValueType.TEXT, ValueType.BLANK):
        if not isinstance(value, str):
            return PatchIssue(coordinate, ERR_BAD_VALUE, "Text is required.")
        return None
    return PatchIssue(coordinate, ERR_BAD_VALUE, "This value cannot be written.")


def excel_serial(value: _dt.datetime, date1904: bool) -> float:
    """Excel serial for a datetime in the workbook's date system, with the 1900 leap-year bug kept for 1900."""
    if date1904:
        delta = value - _EPOCH_1904
    else:
        delta = value - _EPOCH_1900
    serial = delta.days + delta.seconds / 86400
    if serial == int(serial):
        return int(serial)
    return serial


def patch_worksheet(worksheet_xml: str, document: MasterSheetDocument, date1904: bool = False) -> PatchResult:
    """Validate the whole dirty set, then splice each edited cell. Any issue returns the set unchanged."""
    plan, issues = validate_change_set(document, date1904)
    if issues:
        return PatchResult(ok=False, issues=issues)
    if plan is None:
        return PatchResult(ok=True, worksheet_xml=worksheet_xml)

    xml = worksheet_xml
    patched: list[str] = []
    for state in plan.edits:
        xml, failure = _splice_cell(xml, state, date1904)
        if failure is not None:
            return PatchResult(ok=False, issues=(failure,))
        patched.append(state.coordinate)
    return PatchResult(ok=True, worksheet_xml=xml, patched_coordinates=tuple(patched))


def _splice_cell(xml: str, state: CellState, date1904: bool) -> tuple[str, PatchIssue | None]:
    coordinate = state.coordinate
    pattern = re.compile(_CELL_OPEN % re.escape(coordinate))
    matches = list(pattern.finditer(xml))
    if len(matches) > 1:
        return xml, PatchIssue(coordinate, ERR_CELL_AMBIGUOUS, "The cell appears more than once in the worksheet.")
    if not matches:
        return xml, PatchIssue(coordinate, ERR_CELL_NOT_FOUND, "The cell is not in the worksheet XML.")
    match = matches[0]
    end = _cell_end(xml, match)
    if end is None:
        return xml, PatchIssue(coordinate, ERR_CELL_NOT_FOUND, "The cell element is malformed.")
    original = xml[match.start():end]
    if "<f" in original:
        return xml, PatchIssue(coordinate, "FORMULA_CELL", "Formula cells are never written.")
    if "<hyperlink" in original:
        return xml, PatchIssue(coordinate, "HYPERLINK_CELL", "Hyperlink cells are never written.")
    replacement = _render_cell(match, original, state, date1904)
    return xml[: match.start()] + replacement + xml[end:], None


def _cell_end(xml: str, match: re.Match[str]) -> int | None:
    if match.group("close") == "/>":
        return match.end()
    close = xml.find("</c>", match.end())
    if close == -1:
        return None
    return close + len("</c>")


def _render_cell(match: re.Match[str], original: str, state: CellState, date1904: bool) -> str:
    coordinate = state.coordinate
    style = _attr(match.group("attrs"), "s")
    style_attr = f' s="{style}"' if style is not None else ""
    value = state.current_value
    if value is None:
        return f'<c r="{coordinate}"{style_attr}/>'
    if isinstance(value, str):
        return f'<c r="{coordinate}"{style_attr} t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
    if isinstance(value, _dt.datetime):
        return f'<c r="{coordinate}"{style_attr}><v>{excel_serial(value, date1904)}</v></c>'
    return f'<c r="{coordinate}"{style_attr}><v>{repr(value) if isinstance(value, float) else value}</v></c>'


def _attr(attrs: str, name: str) -> str | None:
    found = re.search(r'\s%s="([^"]*)"' % re.escape(name), attrs)
    return found.group(1) if found else None
