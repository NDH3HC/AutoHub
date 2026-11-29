"""Builds validated HW Info records from header-keyed cells. Shared by the Excel and email readers.

Column order never decides S or B: values are placed by the field their header names. Pattern failures keep the
raw value and add a warning, except a Honda part number that does not look like a part number, which is not used.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.core.hw_info import aliases as A
from app.core.hw_info.models import HwInfoRecord, HwInfoSourceType
from app.core.hw_info.quality import IdentifierQuality, customer_part_quality
from app.core.hw_info.normalize import (
    b_pattern_matches,
    clean_identifier,
    customer_fi_pattern_matches,
    honda_pattern_matches,
    s_pattern_matches,
)


def _text(value: Any) -> str | None:
    return clean_identifier(value)


def build_record(
    cells: Mapping[str, Any],
    *,
    source_type: HwInfoSourceType,
    source_name: str,
    source_location: str | None,
    source_row: int | None,
    warnings: list[str],
) -> HwInfoRecord | None:
    """One record from field-keyed cells, or None when no usable Honda part number is present.

    `cells` maps HW field names (see aliases) to raw values. A row with no S, no B and no Honda part number is skipped.
    """
    honda_raw = _text(cells.get(A.HONDA))
    s_raw = _text(cells.get(A.S_NUMBER))
    b_raw = _text(cells.get(A.B_NUMBER))
    if honda_raw is not None and not honda_pattern_matches(honda_raw):
        warnings.append(f"Row {source_row}: value in the Honda part number column does not match 37820- and was not used.")
        honda_raw = None
    if honda_raw is None:
        if s_raw or b_raw:
            warnings.append(f"Row {source_row}: S or B Number present without a usable Honda part number; row skipped.")
        return None
    if s_raw is not None and not s_pattern_matches(s_raw):
        warnings.append(f"Row {source_row}: S Number does not start with 0261S; kept as read.")
    if b_raw is not None and not b_pattern_matches(b_raw):
        warnings.append(f"Row {source_row}: B Number does not start with 0261B; kept as read.")
    customer = _text(cells.get(A.CUSTOMER_FI))
    quality = customer_part_quality(customer)
    if customer is not None and not customer_fi_pattern_matches(customer):
        warnings.append(f"Row {source_row}: customer part number does not start with 37805-; kept as read.")
    if quality is IdentifierQuality.TRUNCATED:
        warnings.append(f"Row {source_row}: customer part number looks incomplete; kept as read.")
    return HwInfoRecord(
        honda_part_number=honda_raw,
        s_number=s_raw,
        b_number=b_raw,
        customer_part_number=customer,
        market=_text(cells.get(A.MARKET)),
        mp=_text(cells.get(A.MP)),
        eu_mark=_text(cells.get(A.EU_MARK)),
        ss_id=_text(cells.get(A.SS_ID)),
        remark=_text(cells.get(A.REMARK)),
        predecessor_s_number=_text(cells.get(A.PREDECESSOR_S)),
        predecessor_b_number=None,
        source_type=source_type,
        source_name=source_name,
        source_location=source_location,
        source_row=source_row,
        customer_quality=quality.value if quality else None,
    )
