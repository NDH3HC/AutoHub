"""EMS components of Bosch parts: header-driven normalization of the verified layouts.

Layouts are detected by header meaning, not by slide. A table is an EMS table only when its header carries a component
name header (Component or Part Name) together with at least one of Supplier, Part No., or Remarks.
Known headers map to typed fields; every other column is kept in additional_fields. S Number and B Number are not
mapped because no verified KoM table carries them, and a Part No. header is never treated as an S or B number.
Identifiers are kept verbatim as strings: no stripping, no numeric conversion, no spacing or dash normalization.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.pptx.pptx_detailed_models import DetailedTableInfo

_HEADER_MAP = {
    "no": "sequence_number",
    "no.": "sequence_number",
    "#": "sequence_number",
    "component": "component_name",
    "component name": "component_name",
    "supplier": "supplier",
    "part name": "part_name",
    "part no": "part_number",
    "part no.": "part_number",
    "part number": "part_number",
    "type": "part_type",
    "remarks": "remarks",
    "remark": "remarks",
}
_COMPONENT_HEADERS = frozenset({"component_name", "part_name"})
_SUPPORTING_HEADERS = frozenset({"supplier", "part_number", "remarks"})


def _header_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _field_for(header: str) -> str | None:
    return _HEADER_MAP.get(_header_key(header))


@dataclass(frozen=True, slots=True)
class EmsComponent:
    slide_number: int
    source_shape: str
    source_row: int
    sequence_number: str | None
    component_name: str | None
    supplier: str | None
    part_name: str | None
    part_number: str | None
    part_type: str | None
    remarks: str | None
    additional_fields: tuple[tuple[str, str | None], ...] = field(default_factory=tuple)
    source_cells: tuple[tuple[int, int], ...] = field(default_factory=tuple)
    raw_row: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class EmsTable:
    slide_number: int
    source_shape: str
    layout: str
    headers: tuple[str, ...]
    present_fields: tuple[str, ...]
    components: tuple[EmsComponent, ...]


def is_ems_table(table: DetailedTableInfo) -> bool:
    if table.rows < 2 or table.columns < 2:
        return False
    fields = {_field_for(table.cell(0, c).normalized_text) for c in range(table.columns)}
    return bool(fields & _COMPONENT_HEADERS) and bool(fields & _SUPPORTING_HEADERS)


def _layout_name(present: set[str]) -> str:
    if "part_number" in present and "part_name" in present:
        return "PART_LIST"
    return "COMPONENT_SUPPLIER"


def normalize_ems(table: DetailedTableInfo) -> EmsTable:
    headers = tuple(table.cell(0, c).normalized_text for c in range(table.columns))
    mapped = [_field_for(h) for h in headers]
    present = {m for m in mapped if m}
    components: list[EmsComponent] = []
    for r in range(1, table.rows):
        row = [table.cell(r, c).normalized_text for c in range(table.columns)]
        if not any(row):
            continue
        values: dict[str, str | None] = {}
        extra: list[tuple[str, str | None]] = []
        cells: list[tuple[int, int]] = []
        for c, header in enumerate(headers):
            text = row[c]
            cells.append((r, c))
            target = mapped[c]
            if target is None:
                if header:
                    extra.append((header, text or None))
                continue
            values[target] = text or None
        components.append(
            EmsComponent(
                slide_number=table.source.slide_number,
                source_shape=table.source.shape_name,
                source_row=r,
                sequence_number=values.get("sequence_number"),
                component_name=values.get("component_name"),
                supplier=values.get("supplier"),
                part_name=values.get("part_name"),
                part_number=values.get("part_number"),
                part_type=values.get("part_type"),
                remarks=values.get("remarks"),
                additional_fields=tuple(extra),
                source_cells=tuple(cells),
                raw_row=tuple(row),
            )
        )
    return EmsTable(
        slide_number=table.source.slide_number,
        source_shape=table.source.shape_name,
        layout=_layout_name(present),
        headers=headers,
        present_fields=tuple(sorted(present)),
        components=tuple(components),
    )
