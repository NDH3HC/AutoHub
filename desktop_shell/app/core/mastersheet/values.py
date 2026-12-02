"""Typed value normalisation and type-aware equality for MasterSheet edits. Pure functions, no Qt, no Excel.

Each edit is normalised according to the cell's value type before it is stored. Equality compares typed values,
never formatted text, so the number 1 and the text "1" are different values and an identifier keeps its leading zeros.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
from dataclasses import dataclass
from typing import Any

from app.core.mastersheet.models import ValueType

PLACEHOLDER_TEXTS = frozenset({"yyyy/mm/dd", "yyyymm/dd", "yyyy/mm"})
_DATE_INPUT = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")


@dataclass(frozen=True, slots=True)
class ValueResult:
    """A normalised value, or an error code with a user-facing reason. Exactly one of the two is meaningful."""

    ok: bool
    value: Any = None
    error_code: str = ""
    reason: str = ""


def _ok(value: Any) -> ValueResult:
    return ValueResult(ok=True, value=value)


def _fail(code: str, reason: str) -> ValueResult:
    return ValueResult(ok=False, error_code=code, reason=reason)


def normalize_edit(text: Any, value_type: ValueType) -> ValueResult:
    """Normalise user input for a cell of `value_type`. Input is never coerced silently: invalid input fails."""
    if text is None:
        return _ok(None)
    if isinstance(text, (int, float, _dt.date, _dt.datetime)) and not isinstance(text, bool):
        return _normalize_typed(text, value_type)
    raw = str(text)
    if raw.strip() == "":
        return _ok(None)
    if raw.strip().casefold() in PLACEHOLDER_TEXTS:
        return _fail("PLACEHOLDER", "This is template placeholder text, not a value.")
    if value_type is ValueType.DATE:
        return _normalize_date_text(raw)
    if value_type is ValueType.NUMBER:
        return _normalize_number_text(raw)
    if value_type in (ValueType.TEXT, ValueType.BLANK):
        return _ok(raw)
    return _fail("UNSUPPORTED_TYPE", "This cell type cannot be edited.")


def _normalize_typed(value: Any, value_type: ValueType) -> ValueResult:
    if isinstance(value, float) and not math.isfinite(value):
        return _fail("INVALID_NUMBER", "Enter a finite number.")
    if isinstance(value, _dt.datetime):
        value = value.replace(microsecond=0)
        return _ok(value) if value_type is ValueType.DATE else _fail("TYPE_MISMATCH", "Expected a date.")
    if isinstance(value, _dt.date):
        return _ok(_dt.datetime(value.year, value.month, value.day)) if value_type is ValueType.DATE else _fail(
            "TYPE_MISMATCH", "Expected a date."
        )
    if isinstance(value, (int, float)):
        if value_type is ValueType.NUMBER:
            return _ok(value)
        return _fail("TYPE_MISMATCH", "This cell takes text; enter the value as text.")
    return _fail("TYPE_MISMATCH", "Unsupported input type.")


def _normalize_date_text(raw: str) -> ValueResult:
    match = _DATE_INPUT.match(raw.strip())
    if not match:
        return _fail("INVALID_DATE", "Enter a date as yyyy-mm-dd.")
    year, month, day = (int(part) for part in match.groups())
    try:
        return _ok(_dt.datetime(year, month, day))
    except ValueError:
        return _fail("INVALID_DATE", "This is not a real calendar date.")


def _normalize_number_text(raw: str) -> ValueResult:
    text = raw.strip()
    try:
        number = float(text)
    except ValueError:
        return _fail("INVALID_NUMBER", "Enter a number.")
    if not math.isfinite(number):
        return _fail("INVALID_NUMBER", "Enter a finite number.")
    if number.is_integer() and "." not in text and "e" not in text.casefold():
        return _ok(int(number))
    return _ok(number)


def values_equal(first: Any, second: Any) -> bool:
    """Type-aware equality: a date equals the same date, 1 is not "1", and blank equals blank only."""
    if first is None or second is None:
        return first is None and second is None
    if isinstance(first, bool) or isinstance(second, bool):
        return type(first) is type(second) and first == second
    if isinstance(first, (_dt.date, _dt.datetime)) or isinstance(second, (_dt.date, _dt.datetime)):
        return _as_datetime(first) == _as_datetime(second)
    if isinstance(first, (int, float)) and isinstance(second, (int, float)):
        return float(first) == float(second)
    if isinstance(first, str) and isinstance(second, str):
        return first == second
    return False


def _as_datetime(value: Any) -> _dt.datetime | None:
    if isinstance(value, _dt.datetime):
        return value.replace(microsecond=0)
    if isinstance(value, _dt.date):
        return _dt.datetime(value.year, value.month, value.day)
    return None
