"""Qt-free filtering, search, counts and copy text for HW Info. The page only displays what this module returns."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from app.core.hw_info.dataset import conflicting_keys
from app.core.hw_info.models import HwInfoDataset, HwInfoRecord, HwInfoSourceType
from app.core.hw_info.normalize import comparison_key

MISSING = "-"


class HwFilter(Enum):
    ALL = "All records"
    COMPLETE = "Complete"
    MISSING_S = "Missing S"
    MISSING_B = "Missing B"
    CONFLICTS = "Conflicts"
    EXCEL = "Excel"
    EMAIL = "Email"


@dataclass(frozen=True, slots=True)
class HwSummary:
    records: int
    complete: int
    missing_s: int
    missing_b: int
    conflicts: int


def summary(dataset: HwInfoDataset) -> HwSummary:
    return HwSummary(
        records=len(dataset.records),
        complete=sum(1 for r in dataset.records if r.s_number and r.b_number),
        missing_s=sum(1 for r in dataset.records if not r.s_number),
        missing_b=sum(1 for r in dataset.records if not r.b_number),
        conflicts=len(dataset.conflicts),
    )


def _matches_filter(record: HwInfoRecord, selected: HwFilter, conflict_keys: frozenset[str]) -> bool:
    key = comparison_key(record.honda_part_number)
    if selected is HwFilter.ALL:
        return True
    if selected is HwFilter.COMPLETE:
        return bool(record.s_number and record.b_number)
    if selected is HwFilter.MISSING_S:
        return not record.s_number
    if selected is HwFilter.MISSING_B:
        return not record.b_number
    if selected is HwFilter.CONFLICTS:
        return key in conflict_keys
    if selected is HwFilter.EXCEL:
        return record.source_type is HwInfoSourceType.EXCEL
    return record.source_type is HwInfoSourceType.EMAIL


def _haystack(record: HwInfoRecord) -> str:
    parts = (
        record.honda_part_number,
        record.customer_part_number,
        record.s_number,
        record.b_number,
        record.market,
        record.mp,
        record.eu_mark,
        record.ss_id,
        record.remark,
        record.source_name,
    )
    return " ".join(part for part in parts if part).casefold()


def filtered_rows(dataset: HwInfoDataset, selected: HwFilter, query: str) -> tuple[HwInfoRecord, ...]:
    """Records matching the filter and every whitespace-separated search term (all terms must match)."""
    conflict_keys = conflicting_keys(dataset)
    terms = [term for term in query.casefold().split() if term]
    return tuple(
        record
        for record in dataset.records
        if _matches_filter(record, selected, conflict_keys)
        and all(term in _haystack(record) for term in terms)
    )


def display_value(value: str | None) -> str:
    return value if value else MISSING


def copy_numbers(rows: Iterable[HwInfoRecord], which: str) -> str:
    """One value per line for S or B numbers, from the given (already filtered) rows; blanks and repeats are skipped."""
    values = (record.s_number if which == "s" else record.b_number for record in rows)
    return "\n".join(dict.fromkeys(value for value in values if value))


_COLUMNS = ("Honda Part Number", "S Number", "B Number", "Market", "MP", "Source")


def copy_table(rows: Iterable[HwInfoRecord]) -> str:
    """Tab-separated table of the given rows with the visible columns; missing values are written as '-'."""
    lines = ["\t".join(_COLUMNS)]
    for record in rows:
        lines.append(
            "\t".join(
                [
                    display_value(record.honda_part_number),
                    display_value(record.s_number),
                    display_value(record.b_number),
                    display_value(record.market),
                    display_value(record.mp),
                    record.source_type.value,
                ]
            )
        )
    return "\n".join(lines)
