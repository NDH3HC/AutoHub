"""Header aliases for HW Info columns. A header matches when a confirmed alias appears in its normalized text.

Aliases come from supplied Excel and email structures. A matched header is only used when its values also pass
the field's value pattern (see normalize). Column order is never used to decide S or B.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.core.hw_info.normalize import display

HONDA = "honda_part_number"
CUSTOMER_FI = "customer_part_number"
S_NUMBER = "s_number"
B_NUMBER = "b_number"
MARKET = "market"
MP = "mp"
EU_MARK = "eu_mark"
SS_ID = "ss_id"
REMARK = "remark"
PREDECESSOR_B = "predecessor_b_number"
PREDECESSOR_S = "predecessor_s_number"

_ALIASES: dict[str, tuple[str, ...]] = {
    HONDA: (
        "customer order number (hw parts number)",
        "customer order number",
        "hw parts number",
        "honda parts no. (customer snr)",
        "customer snr",
        "honda part number",
        "honda part no.",
        "honda part no",
    ),
    CUSTOMER_FI: (
        "field 15 customer part number",
        "customer part number",
    ),
    S_NUMBER: (
        "bosch ecu series p/n",
        "bosch hw ident no. (sachnummer hw)",
        "bosch hw ident no.",
        "bosch hw ident number",
        "sachnummer hw",
        "s number",
        "s-number",
    ),
    B_NUMBER: (
        "bosch ecu sample p/n (b no.)",
        "bosch hw development number (b-nummer)",
        "bosch hw development number",
        "b-nummer",
        "b number",
        "b-number",
        "b no.",
    ),
    MARKET: ("market",),
    MP: ("mpx", "mp"),
    EU_MARK: ("field 13 eu mark", "eu mark"),
    SS_ID: ("field 14 ss id", "ss id", "ss-id"),
    REMARK: ("remark", "predecessor ecu p/n remark"),
    PREDECESSOR_S: ("predecessor bosch ecu p/n",),
}

# Headers that contain a Honda alias but are check flags, not part numbers (e.g. "HONDA Parts No. [For Contents check]").
_EXCLUDED_HEADER_MARKERS = ("contents check", "contetns check", "for contents")

# Short aliases are compared to the whole header, so 'mp' never matches inside another word.
_EXACT_ONLY = frozenset({"mp", "mpx", "market", "remark", "b no.", "s number", "b number", "ss id", "ss-id"})


def header_text(value: Any) -> str:
    """Normalized header text: line breaks and repeated spaces collapsed, case folded."""
    return " ".join(display(value).casefold().split())


def _alias_hit(text: str, aliases: Iterable[str]) -> bool:
    return any((text == alias) if alias in _EXACT_ONLY else (alias in text) for alias in aliases)


def field_for_header(value: Any) -> str | None:
    """The single HW field a header names. None when no alias or more than one field matches."""
    text = header_text(value)
    if not text or any(marker in text for marker in _EXCLUDED_HEADER_MARKERS):
        return None
    matches = [field for field, aliases in _ALIASES.items() if _alias_hit(text, aliases)]
    return matches[0] if len(matches) == 1 else None
