"""Identifier quality for customer/FI part numbers. Describes the source value; never changes or completes it.

A value is TRUNCATED only when it visibly ends mid-token (a trailing hyphen or a bare 37805 fragment). Anything not
confirmed complete is UNKNOWN. A truncated value is kept as read and is never used as a confident matching key.
"""

from __future__ import annotations

import re
from enum import Enum

from app.core.hw_info.normalize import clean_identifier

_COMPLETE = re.compile(r"^37805-[0-9A-Z]{2,3}-[0-9A-Z]{2,4}(-[0-9A-Z]{1,3})?$")
_VISIBLY_TRUNCATED = re.compile(r"^37805-?[0-9A-Z]{0,2}$")


class IdentifierQuality(Enum):
    COMPLETE = "complete"
    TRUNCATED = "truncated"
    UNKNOWN = "unknown"
    INVALID = "invalid"


def customer_part_quality(value: str | None) -> IdentifierQuality | None:
    """Quality of a customer part number as read; None when the source has no value."""
    text = clean_identifier(value)
    if text is None:
        return None
    if text.endswith("-") or _VISIBLY_TRUNCATED.fullmatch(text):
        return IdentifierQuality.TRUNCATED
    if _COMPLETE.fullmatch(text):
        return IdentifierQuality.COMPLETE
    if not any(character.isdigit() for character in text):
        return IdentifierQuality.INVALID
    return IdentifierQuality.UNKNOWN
