"""Normalize Basic specification blocks into typed fields. No fixed field list: every label is kept.

VARIANT_MATRIX: column 0 holds specification names; the header row holds variant keys. Values stay as written.
LABEL_VALUE: label/value pairs, vertical (label column, value column) or horizontal (labels in a row above values).
Units are taken only from an explicit parenthesised label suffix, recorded with their source, never converted.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from app.core.pptx.pptx_detailed_models import DetailedTableInfo

_UNIT_SUFFIX = re.compile(r"[（(]\s*([^()（）]{1,20}?)\s*[)）]\s*$")
# A unit is a short token of unit characters only (letters, digits, / - ² ³ . ·); plain words are not units.
_UNIT_TOKEN = re.compile(r"^[A-Za-z°µμ²³][A-Za-z0-9°µμ²³/\-·.]{0,11}(?:/[A-Za-z0-9°µμ²³\-·.]{1,8})?$")
_MISSING = None


def normalize_key(text: str) -> str:
    """Matching key only: width-fold, collapse whitespace, lowercase. The displayed name is never changed."""
    folded = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", " ", folded).strip().lower()


_KNOWN_UNITS = frozenset({"cc", "kw", "ps", "mm", "nm", "rpm", "kg", "l", "v", "a", "%"})


def _is_unit(token: str) -> bool:
    """A unit is either a known unit spelling or a compound token with a separator; a plain word is not a unit."""
    lowered = token.lower()
    if lowered in _KNOWN_UNITS:
        return True
    return bool(_UNIT_TOKEN.match(token)) and ("/" in token or "-" in token or any(ch.isdigit() for ch in token))


def split_unit(label: str) -> tuple[str, str | None]:
    """Split a trailing parenthesised unit from the label. Returns (label without unit, unit or None)."""
    match = _UNIT_SUFFIX.search(label)
    if match is None:
        return label, None
    unit = match.group(1).strip()
    if not _is_unit(unit):
        return label, None
    return label[: match.start()].rstrip(), unit


@dataclass(frozen=True, slots=True)
class CellRef:
    slide_number: int
    row: int
    column: int


@dataclass(frozen=True, slots=True)
class BasicField:
    name: str
    normalized_name: str
    values_by_variant: dict[str, str | None]
    unit: str | None
    unit_source: str | None
    source_slide: int
    source_shape: str
    source_cells: tuple[CellRef, ...]
    raw_values: tuple[str, ...]
    merged_variants: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BasicLabelValue:
    label: str
    normalized_label: str
    value: str | None
    unit: str | None
    unit_source: str | None
    source_slide: int
    source_shape: str
    source_cells: tuple[CellRef, ...]
    raw_text: str


@dataclass(frozen=True, slots=True)
class BasicNormalization:
    fields: tuple[BasicField, ...] = ()
    label_values: tuple[BasicLabelValue, ...] = ()
    variant_keys: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = ()


def _cell(table: DetailedTableInfo, r: int, c: int) -> str:
    return table.cell(r, c).normalized_text


def _value_cell(table: DetailedTableInfo, r: int, c: int) -> tuple[str, bool]:
    """A spanned cell has no text of its own; its value is the merge origin's, flagged as merged."""
    cell = table.cell(r, c)
    if cell.is_spanned:
        return _cell(table, cell.origin_row, cell.origin_column), True
    return cell.normalized_text, False


def _value_or_missing(text: str) -> str | None:
    return text if text else _MISSING


def normalize_variant_matrix(table: DetailedTableInfo) -> BasicNormalization:
    """Column 0 is the specification name; row 0 gives the variant keys from column 1 onward."""
    slide = table.source.slide_number
    shape = table.source.shape_name
    variants = [(c, _cell(table, 0, c)) for c in range(1, table.columns)]
    variant_keys = tuple(name for _, name in variants if name)
    fields: list[BasicField] = []
    warnings: list[str] = []
    for r in range(1, table.rows):
        raw_label = _cell(table, r, 0)
        if not raw_label:
            continue
        label, unit = split_unit(raw_label)
        values: dict[str, str | None] = {}
        raw_values: list[str] = []
        merged: list[str] = []
        cells: list[CellRef] = [CellRef(slide, r, 0)]
        for c, variant in variants:
            if not variant:
                continue
            text, was_merged = _value_cell(table, r, c)
            values[variant] = _value_or_missing(text)
            raw_values.append(text)
            if was_merged:
                merged.append(variant)
            cells.append(CellRef(slide, r, c))
        if all(v is None for v in values.values()):
            warnings.append(f"row {r}: no values for variants")
        fields.append(
            BasicField(
                name=raw_label,
                normalized_name=normalize_key(label),
                values_by_variant=values,
                unit=unit,
                unit_source="label" if unit else None,
                source_slide=slide,
                source_shape=shape,
                source_cells=tuple(cells),
                raw_values=tuple(raw_values),
                merged_variants=tuple(merged),
                warnings=(),
            )
        )
    return BasicNormalization(fields=tuple(fields), variant_keys=variant_keys, warnings=tuple(warnings))


def normalize_label_value(table: DetailedTableInfo) -> BasicNormalization:
    """Vertical pairs: column 0 label, column 1 value. Horizontal pairs: labels in row 0, values in row 1."""
    slide = table.source.slide_number
    shape = table.source.shape_name
    pairs: list[BasicLabelValue] = []
    if table.columns == 2:
        for r in range(table.rows):
            raw = _cell(table, r, 0)
            if not raw:
                continue
            label, unit = split_unit(raw)
            value = _cell(table, r, 1)
            pairs.append(
                BasicLabelValue(
                    label=raw,
                    normalized_label=normalize_key(label),
                    value=_value_or_missing(value),
                    unit=unit,
                    unit_source="label" if unit else None,
                    source_slide=slide,
                    source_shape=shape,
                    source_cells=(CellRef(slide, r, 0), CellRef(slide, r, 1)),
                    raw_text=f"{raw} | {value}",
                )
            )
    else:
        for c in range(table.columns):
            raw = _cell(table, 0, c)
            if not raw or table.rows < 2:
                continue
            label, unit = split_unit(raw)
            value = _cell(table, 1, c)
            pairs.append(
                BasicLabelValue(
                    label=raw,
                    normalized_label=normalize_key(label),
                    value=_value_or_missing(value),
                    unit=unit,
                    unit_source="label" if unit else None,
                    source_slide=slide,
                    source_shape=shape,
                    source_cells=(CellRef(slide, 0, c), CellRef(slide, 1, c)),
                    raw_text=f"{raw} | {value}",
                )
            )
    return BasicNormalization(label_values=tuple(pairs))
