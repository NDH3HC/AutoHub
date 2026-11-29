"""Pure helpers for Excel addresses, ranges, headers, and emptiness. No I/O and no engine imports."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

from app.core.excel.excel_models import CellRange, HeaderMap

_CELL_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")
_RANGE_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?$")
_MAX_COLUMN = 16384
_MAX_ROW = 1048576


def column_letter_to_index(letters: str) -> int:
    """Convert 'A' to 1, 'Z' to 26, 'AA' to 27."""
    value = letters.strip().upper()
    if not value or not value.isalpha() or len(value) > 3:
        raise ValueError(f"Invalid column letters: {letters!r}")
    index = 0
    for char in value:
        index = index * 26 + (ord(char) - ord("A") + 1)
    if index > _MAX_COLUMN:
        raise ValueError(f"Column {letters!r} is beyond the Excel limit.")
    return index


def column_index_to_letter(index: int) -> str:
    """Convert 1 to 'A', 26 to 'Z', 27 to 'AA'."""
    if index < 1 or index > _MAX_COLUMN:
        raise ValueError(f"Column index out of range: {index}")
    letters = []
    current = index
    while current:
        current, remainder = divmod(current - 1, 26)
        letters.append(chr(ord("A") + remainder))
    return "".join(reversed(letters))


def parse_cell_address(address: str) -> tuple[int, int]:
    """Return (row, column) for an address such as 'B4' or '$B$4'."""
    match = _CELL_RE.match(address.strip())
    if match is None:
        raise ValueError(f"Invalid cell address: {address!r}")
    row = int(match.group(2))
    if row < 1 or row > _MAX_ROW:
        raise ValueError(f"Row out of range in address: {address!r}")
    return row, column_letter_to_index(match.group(1))


def parse_range(address: str) -> CellRange:
    """Parse 'B4' or 'B4:D10' into a CellRange. A single cell becomes a 1x1 range."""
    match = _RANGE_RE.match(address.strip())
    if match is None:
        raise ValueError(f"Invalid range: {address!r}")
    first_row = int(match.group(2))
    first_col = column_letter_to_index(match.group(1))
    if match.group(3) is None:
        return CellRange(first_row, first_col, first_row, first_col)
    last_row = int(match.group(4))
    last_col = column_letter_to_index(match.group(3))
    return CellRange(
        min(first_row, last_row),
        min(first_col, last_col),
        max(first_row, last_row),
        max(first_col, last_col),
    )


def normalize_header(value: Any) -> str:
    """Case-, whitespace-, and line-break-insensitive key for header matching."""
    if value is None:
        return ""
    text = str(value).replace("\r", " ").replace("\n", " ")
    return " ".join(text.split()).casefold()


def build_header_map(row_values: Sequence[Any], header_row: int, first_column: int = 1) -> HeaderMap:
    """Map normalized headers to absolute 1-based columns; duplicates are reported, not hidden."""
    columns: dict[str, int] = {}
    counts: Counter[str] = Counter()
    for offset, raw in enumerate(row_values):
        key = normalize_header(raw)
        if not key:
            continue
        counts[key] += 1
        columns.setdefault(key, first_column + offset)
    duplicates = tuple(sorted(key for key, count in counts.items() if count > 1))
    return HeaderMap(header_row=header_row, columns=columns, duplicates=duplicates)


def is_empty_row(values: Iterable[Any]) -> bool:
    for value in values:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return False
    return True


def ensure_unique_headers(header_map: HeaderMap) -> None:
    """Raise ValueError when duplicate headers make a column lookup ambiguous."""
    if header_map.duplicates:
        names = ", ".join(header_map.duplicates)
        raise ValueError(f"Duplicate headers found: {names}")
