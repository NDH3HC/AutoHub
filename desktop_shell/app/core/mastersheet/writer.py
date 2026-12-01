"""Targeted MasterSheet worksheet patcher: validates the whole dirty set, then splices only the edited cell elements.

No Qt. The document is the authority for editability; this module adds the XML rules and never bypasses them.
Patching is text splicing on the original worksheet XML, so every byte outside the edited cells is preserved.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
from dataclasses import dataclass, field

from app.core.mastersheet.document import CellState, MasterSheetDocument
from app.core.mastersheet.models import ValueType, column_letter
from app.core.mastersheet.shared_strings import SharedStringsError, SharedStringTable, text_element

ERR_SET_INVALID = "CHANGE_SET_INVALID"
ERR_NOT_DIRTY = "NOT_DIRTY"
ERR_OUTSIDE_TABLE = "OUTSIDE_TABLE"
ERR_STALE_STATE = "STALE_STATE"
ERR_MISSING_ROW = "MISSING_ROW"
ERR_BAD_VALUE = "BAD_VALUE"
ERR_CELL_NOT_FOUND = "CELL_NOT_FOUND"
ERR_CELL_AMBIGUOUS = "CELL_AMBIGUOUS"
ERR_UNSUPPORTED_SOURCE = "UNSUPPORTED_SOURCE_TYPE"

# Excel stores serial dates as days from the epoch; 1900 system counts 1900-02-29 that never existed.
_EPOCH_1900 = _dt.datetime(1899, 12, 30)
_EPOCH_1904 = _dt.datetime(1904, 1, 1)
# Dates before this are not reliably representable in the 1900 system (Excel's phantom 1900-02-29 shifts them).
_MIN_1900_DATE = _dt.datetime(1900, 3, 1)

# Characters XML 1.0 cannot store, plus CR (XML parsers normalize it to LF, so it would not round-trip).
_UNSTORABLE_TEXT = re.compile("[\x00-\x08\x0b\x0c\x0d\x0e-\x1f\ufffe\uffff\ud800-\udfff]")
# Source cell types whose stored value is rewritten safely. b (boolean), e (error) and str (formula text) are refused.
_REWRITABLE_SOURCE_TYPES = frozenset({None, "n", "s", "inlineStr"})

_CELL_OPEN = r'<c\s+r="%s"(?P<attrs>[^>]*?)(?P<close>/>|>)'
_CHILD_VALUE = re.compile(r"<v\b[^>]*/>|<v\b[^>]*>.*?</v>|<is\b[^>]*/>|<is\b[^>]*>.*?</is>", re.DOTALL)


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
    patched_coordinates: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    # New sharedStrings part text, or None when the part is unchanged (or the workbook has no shared strings part).
    shared_strings_xml: str | None = None
    shared_string_count_delta: int = 0
    appended_shared_strings: int = 0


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
        if _UNSTORABLE_TEXT.search(value):
            return PatchIssue(coordinate, ERR_BAD_VALUE, "The text contains characters that cannot be stored.")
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


@dataclass(frozen=True, slots=True)
class _Located:
    """A validated target cell: its span in the worksheet XML and the parts that survive a rewrite."""

    state: CellState
    start: int
    end: int
    open_part: str  # start tag without its closing '>' or '/>'
    inner: str  # children between the start tag and </c>; empty for a self-closing cell
    source_type: str | None


def patch_worksheet(
    worksheet_xml: str,
    document: MasterSheetDocument,
    date1904: bool = False,
    shared_strings_xml: str | None = None,
) -> PatchResult:
    """Validate the whole dirty set and locate every target before any splice. Any issue returns no XML.

    With `shared_strings_xml`, text is written as shared-string references; without it, text is written inline.
    """
    plan, issues = validate_change_set(document, date1904)
    if issues:
        return PatchResult(ok=False, issues=issues)
    if plan is None:
        return PatchResult(ok=True, worksheet_xml=worksheet_xml)

    located: list[_Located] = []
    failures: list[PatchIssue] = []
    for state in plan.edits:
        found = _locate(worksheet_xml, state)
        if isinstance(found, PatchIssue):
            failures.append(found)
        else:
            located.append(found)
    if failures:
        return PatchResult(ok=False, issues=tuple(failures))

    text_edits = [item for item in located if isinstance(item.state.current_value, str)]
    # Every text edit becomes a reference; every edited cell that was a shared-string reference stops being one.
    count_delta = len(text_edits) - sum(1 for item in located if item.source_type == "s")

    indexes: dict[str, int] = {}
    new_sst: str | None = None
    appended = 0
    if shared_strings_xml is not None:
        try:
            edit = SharedStringTable(shared_strings_xml).with_changes(
                [item.state.current_value for item in text_edits], count_delta
            )
        except SharedStringsError as error:
            return PatchResult(ok=False, issues=(PatchIssue("", ERR_BAD_VALUE, str(error)),))
        indexes = {item.state.coordinate: index for item, index in zip(text_edits, edit.indexes)}
        appended = edit.appended
        new_sst = edit.xml if edit.xml != shared_strings_xml else None

    xml = worksheet_xml
    for item in sorted(located, key=lambda entry: entry.start, reverse=True):
        replacement = _render_cell(item, date1904, indexes.get(item.state.coordinate))
        xml = xml[: item.start] + replacement + xml[item.end:]
    return PatchResult(
        ok=True,
        worksheet_xml=xml,
        patched_coordinates=tuple(state.coordinate for state in plan.edits),
        shared_strings_xml=new_sst,
        shared_string_count_delta=count_delta if shared_strings_xml is not None else 0,
        appended_shared_strings=appended,
    )


def _locate(xml: str, state: CellState) -> _Located | PatchIssue:
    coordinate = state.coordinate
    matches = list(re.finditer(_CELL_OPEN % re.escape(coordinate), xml))
    if len(matches) > 1:
        return PatchIssue(coordinate, ERR_CELL_AMBIGUOUS, "The cell appears more than once in the worksheet.")
    if not matches:
        return PatchIssue(coordinate, ERR_CELL_NOT_FOUND, "The cell is not in the worksheet XML.")
    match = matches[0]
    end = _cell_end(xml, match)
    if end is None:
        return PatchIssue(coordinate, ERR_CELL_NOT_FOUND, "The cell element is malformed.")
    original = xml[match.start():end]
    if "<f" in original:
        return PatchIssue(coordinate, "FORMULA_CELL", "Formula cells are never written.")
    if "<hyperlink" in original:
        return PatchIssue(coordinate, "HYPERLINK_CELL", "Hyperlink cells are never written.")
    source_type = _attr(match.group("attrs"), "t")
    if source_type not in _REWRITABLE_SOURCE_TYPES:
        return PatchIssue(coordinate, ERR_UNSUPPORTED_SOURCE, "This stored cell type cannot be rewritten.")
    close = match.group("close")
    start_tag = match.group(0)
    open_part = start_tag[: -len(close)]
    inner = "" if close == "/>" else original[len(start_tag): -len("</c>")]
    return _Located(
        state=state,
        start=match.start(),
        end=end,
        open_part=open_part,
        inner=inner,
        source_type=source_type,
    )


def _cell_end(xml: str, match: re.Match[str]) -> int | None:
    if match.group("close") == "/>":
        return match.end()
    close = xml.find("</c>", match.end())
    if close == -1:
        return None
    return close + len("</c>")


def _render_cell(item: _Located, date1904: bool, shared_index: int | None) -> str:
    """Rebuild one cell: keep every start-tag attribute except `t`, and keep children other than `v` and `is`."""
    value = item.state.current_value
    children = _CHILD_VALUE.sub("", item.inner)
    open_part = _set_type(item.open_part, None)
    if value is None:
        body = ""
    elif isinstance(value, str):
        if shared_index is not None:
            open_part = _set_type(item.open_part, "s")
            body = f"<v>{shared_index}</v>"
        else:
            open_part = _set_type(item.open_part, "inlineStr")
            body = f"<is>{text_element(value)}</is>"
    elif isinstance(value, _dt.datetime):
        body = f"<v>{excel_serial(value, date1904)}</v>"
    else:
        body = f"<v>{repr(value) if isinstance(value, float) else value}</v>"
    body += children
    if not body:
        return open_part + "/>"
    return open_part + ">" + body + "</c>"


def _set_type(open_part: str, cell_type: str | None) -> str:
    """Replace only the `t` attribute; every other attribute keeps its original text and order."""
    stripped = re.sub(r'\st="[^"]*"', "", open_part, count=1)
    return stripped if cell_type is None else f'{stripped} t="{cell_type}"'


def _attr(attrs: str, name: str) -> str | None:
    found = re.search(r'\s%s="([^"]*)"' % re.escape(name), attrs)
    return found.group(1) if found else None
