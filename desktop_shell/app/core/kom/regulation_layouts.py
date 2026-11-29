"""Normalize the two confirmed regulation layouts into entries that keep raw cells and source provenance.

PIVOTED: variant codes in a header row (merged across country columns), countries in the next header row,
field groups down column 0 and sub-labels in column 1. Entries are keyed by variant and country.
ROW_ORIENTED: one regulation per row; the first column is the row label, other header columns name the fields.
Values are kept as written. Nothing is copied across merged or empty cells except through an explicit merge region.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.pptx.pptx_detailed_models import DetailedTableInfo


@dataclass(frozen=True, slots=True)
class CellRef:
    slide_number: int
    row: int
    column: int


@dataclass(frozen=True, slots=True)
class RegulationValue:
    field_group: str
    sub_field: str
    value: str
    source: CellRef
    origin_from_merge: bool = False


@dataclass(frozen=True, slots=True)
class RegulationEntry:
    variant: str
    country: str
    values: tuple[RegulationValue, ...]
    layout: str


@dataclass(frozen=True, slots=True)
class RegulationTable:
    layout: str
    slide_number: int
    shape_name: str
    entries: tuple[RegulationEntry, ...] = ()
    raw_rows: tuple[tuple[str, ...], ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = ()


def _text(table: DetailedTableInfo, r: int, c: int) -> str:
    return table.cell(r, c).normalized_text


def _origin_text(table: DetailedTableInfo, r: int, c: int) -> tuple[str, bool]:
    """The text of a merged cell's origin, with a flag so the copy stays traceable to its merge region."""
    cell = table.cell(r, c)
    if cell.is_spanned:
        return _text(table, cell.origin_row, cell.origin_column), True
    return cell.normalized_text, False


def _raw(table: DetailedTableInfo) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(_text(table, r, c) for c in range(table.columns)) for r in range(table.rows))


def normalize_pivoted(table: DetailedTableInfo) -> RegulationTable:
    """Variants across columns (row 0), countries under them (row 1), fields down the rows."""
    slide = table.source.slide_number
    variant_cols: dict[int, str] = {}
    for c in range(1, table.columns):
        name, merged = _origin_text(table, 0, c)
        if name and name.lower() not in {"project"}:
            variant_cols[c] = name
    country_by_col = {c: _text(table, 1, c) for c in variant_cols}

    entries: dict[tuple[str, str], list[RegulationValue]] = {}
    for variant, country in sorted({(v, country_by_col[c]) for c, v in variant_cols.items()}, key=lambda k: (k[0], k[1])):
        entries.setdefault((variant, country), [])
    for c, variant in variant_cols.items():
        country = country_by_col[c]
        key = (variant, country)
        group = ""
        for r in range(2, table.rows):
            label, _ = _origin_text(table, r, 0)
            if label:
                group = label
            sub, _ = _origin_text(table, r, 1)
            value, value_merged = _origin_text(table, r, c)
            if not value and not sub:
                continue
            entries[key].append(
                RegulationValue(
                    field_group=group,
                    sub_field=sub,
                    value=value,
                    source=CellRef(slide, r, c),
                    origin_from_merge=value_merged,
                )
            )

    built = []
    for (variant, country), values in entries.items():
        built.append(RegulationEntry(variant=variant, country=country, values=tuple(values), layout="PIVOTED"))
    return RegulationTable(
        layout="PIVOTED",
        slide_number=slide,
        shape_name=table.source.shape_name,
        entries=built,
        raw_rows=_raw(table),
    )


def normalize_row_oriented(table: DetailedTableInfo) -> RegulationTable:
    """One regulation per row. Header row 0 names the columns; column 0 names the regulation row."""
    slide = table.source.slide_number
    headers = [_text(table, 0, c) for c in range(table.columns)]
    entries: list[RegulationEntry] = []
    for r in range(1, table.rows):
        label = _text(table, r, 0)
        if not label:
            continue
        values = []
        for c in range(1, table.columns):
            value = _text(table, r, c)
            if not value:
                continue
            values.append(
                RegulationValue(
                    field_group=label,
                    sub_field=headers[c],
                    value=value,
                    source=CellRef(slide, r, c),
                )
            )
        entries.append(RegulationEntry(variant="", country="", values=tuple(values), layout="ROW_ORIENTED"))
    return RegulationTable(
        layout="ROW_ORIENTED",
        slide_number=slide,
        shape_name=table.source.shape_name,
        entries=tuple(entries),
        raw_rows=_raw(table),
    )
