"""Typed HW Info records. Identifiers are strings: leading zeros, suffixes such as "-00" and hyphens are data."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class HwInfoSourceType(Enum):
    EXCEL = "Excel"
    EMAIL = "Email"


@dataclass(frozen=True, slots=True)
class HwInfoRecord:
    honda_part_number: str
    s_number: str | None
    b_number: str | None
    customer_part_number: str | None
    market: str | None
    mp: str | None
    eu_mark: str | None
    ss_id: str | None
    remark: str | None
    predecessor_s_number: str | None
    predecessor_b_number: str | None
    source_type: HwInfoSourceType
    source_name: str
    source_location: str | None
    source_row: int | None
    customer_quality: str | None = None


@dataclass(frozen=True, slots=True)
class HwInfoConflict:
    """One Honda part number mapped to more than one S or B Number; every record is kept, none overwritten."""

    honda_part_number_key: str
    records: tuple[HwInfoRecord, ...]


@dataclass(frozen=True, slots=True)
class HwInfoDataset:
    records: tuple[HwInfoRecord, ...]
    source_type: HwInfoSourceType
    source_name: str
    warnings: tuple[str, ...] = ()
    duplicates: tuple[str, ...] = ()
    conflicts: tuple[HwInfoConflict, ...] = field(default_factory=tuple)
