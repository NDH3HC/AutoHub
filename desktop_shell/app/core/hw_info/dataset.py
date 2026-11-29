"""Groups records by Honda part number, marks duplicates and conflicts, and never overwrites a mapping.

Grouping uses only the normalized Honda part number. A missing S or B is never filled from another row.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import replace

from app.core.hw_info.models import HwInfoConflict, HwInfoDataset, HwInfoRecord, HwInfoSourceType
from app.core.hw_info.normalize import comparison_key


_SUFFIX = re.compile(r"-\d{2}$")


def _mapping(record: HwInfoRecord) -> tuple[str, str] | None:
    """Comparable (S, B base) pair; None when either is missing. A trailing -NN suffix is not part of the base."""
    s_key = comparison_key(record.s_number)
    b_base = _SUFFIX.sub("", comparison_key(record.b_number))
    return (s_key, b_base) if s_key and b_base else None


def _merged(group: list[HwInfoRecord]) -> HwInfoRecord:
    """The complete record with the longest B value (keeps its suffix), listing every source location."""
    base = max(group, key=lambda record: (_mapping(record) is not None, len(record.b_number or "")))
    if len(group) == 1:
        return base
    locations = "; ".join(record.source_location or record.source_name for record in group)
    return replace(base, source_location=locations, source_row=None)


def build_dataset(
    records: list[HwInfoRecord],
    *,
    source_type: HwInfoSourceType,
    source_name: str,
    warnings: list[str],
) -> HwInfoDataset:
    """One dataset from records of one source. Duplicates are merged only when S and B agree; conflicts are kept."""
    groups: OrderedDict[str, list[HwInfoRecord]] = OrderedDict()
    for record in records:
        groups.setdefault(comparison_key(record.honda_part_number), []).append(record)

    kept: list[HwInfoRecord] = []
    duplicates: list[str] = []
    conflicts: list[HwInfoConflict] = []
    for key, group in groups.items():
        complete = {_mapping(record) for record in group if _mapping(record) is not None}
        if len(complete) > 1:
            conflicts.append(HwInfoConflict(honda_part_number_key=key, records=tuple(group)))
            kept.extend(group)
            warnings.append(f"Conflict: {group[0].honda_part_number} maps to {len(complete)} different S/B pairs.")
            continue
        if len(group) > 1:
            duplicates.append(key)
            if len({record.b_number for record in group if record.b_number}) > 1:
                warnings.append(f"{group[0].honda_part_number}: B Number differs only by suffix across sources; merged.")
        kept.append(_merged(group))

    return HwInfoDataset(
        records=tuple(kept),
        source_type=source_type,
        source_name=source_name,
        warnings=tuple(warnings),
        duplicates=tuple(duplicates),
        conflicts=tuple(conflicts),
    )


def conflicting_keys(dataset: HwInfoDataset) -> frozenset[str]:
    return frozenset(conflict.honda_part_number_key for conflict in dataset.conflicts)
