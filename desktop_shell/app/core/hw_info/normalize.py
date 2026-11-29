"""Identifier cleanup and comparison keys for HW Info. Display values are kept; only keys are folded.

Nothing here removes letters or suffixes, and nothing converts identifiers to numbers.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

_DASHES = re.compile(r"[\u2010-\u2015\u2212\uFE58\uFE63\uFF0D]")
_SPACE_AROUND_DASH = re.compile(r"\s*-\s*")
_WHITESPACE = re.compile(r"\s+")

_HONDA_PATTERN = re.compile(r"^37820-")
_CUSTOMER_FI_PATTERN = re.compile(r"^37805-")
_S_PATTERN = re.compile(r"^0261S")
_B_PATTERN = re.compile(r"^0261B")


def display(value: Any) -> str:
    """Trimmed text with line breaks turned into single spaces; the original characters are kept."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).replace("\r", " ").replace("\n", " ")
    return _WHITESPACE.sub(" ", text).strip()


def _cleaned(value: Any) -> str:
    text = display(value)
    text = _DASHES.sub("-", text)
    return _SPACE_AROUND_DASH.sub("-", text)


def comparison_key(value: Any) -> str:
    """Key for matching: dashes folded, spaces around hyphens removed, case-insensitive. Empty when blank."""
    return _cleaned(value).casefold()


def clean_identifier(value: Any) -> str | None:
    """Displayable identifier: line breaks removed and dash characters folded; spacing is left as written."""
    text = _DASHES.sub("-", display(value))
    return text or None


def honda_pattern_matches(value: str) -> bool:
    return bool(_HONDA_PATTERN.match(value))


def customer_fi_pattern_matches(value: str) -> bool:
    return bool(_CUSTOMER_FI_PATTERN.match(value))


def s_pattern_matches(value: str) -> bool:
    return bool(_S_PATTERN.match(value))


def b_pattern_matches(value: str) -> bool:
    return bool(_B_PATTERN.match(value))
