"""Variant-oriented view of a System Matrix: one selected variant with its General Information and all sections.

Core, Qt-free. The UI only displays what this module returns; it never resolves or parses.
Values are raw text from the workbook. Unresolved or unselected sections are returned with None, never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.system_matrix.models import MetadataRow, SectionValue, SystemMatrixWorkbook
from app.core.system_matrix.parser import normalize, resolve_section

# Typed General Information fields, matched by exact normalized label only (e.g. "EU-MARK" never matches "EU-MARK確認").
_GENERAL_FIELDS: tuple[tuple[str, frozenset[str]], ...] = (
    ("Part Number", frozenset({"量産部番"})),
    ("Prototype Part Number", frozenset({"試作部番"})),
    ("Destination", frozenset({"仕向け"})),
    ("Represented Country", frozenset({"代表国"})),
    ("Hard Type", frozenset({"hard type", "hardware type"})),
    ("Hard Variation", frozenset({"hard variation", "hardware variation"})),
    ("SS-ID", frozenset({"ss-id", "ssid"})),
    ("EU-MARK", frozenset({"eu-mark"})),
    ("MP No.", frozenset({"mp no", "mp no.", "mp\u3000no."})),
)


@dataclass(frozen=True, slots=True)
class GeneralField:
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class VariantView:
    variant_index: int
    part_number: str
    general: tuple[GeneralField, ...]
    sections: tuple[SectionValue, ...]


def _matching_value(rows: tuple[MetadataRow, ...], variant_index: int, labels: frozenset[str]) -> str:
    for row in rows:
        if normalize(row.label) in labels:
            return row.values_by_variant[variant_index]
    return ""


def build_variant_view(workbook: SystemMatrixWorkbook, variant_index: int) -> VariantView:
    """The view of one variant. `variant_index` indexes `workbook.variants` and every per-variant value."""
    if not 0 <= variant_index < len(workbook.variants):
        raise IndexError("variant index is outside the workbook's variants")
    metadata = workbook.header_metadata + workbook.footer_metadata
    general = tuple(
        GeneralField(label=label, value=_matching_value(metadata, variant_index, labels))
        for label, labels in _GENERAL_FIELDS
    )
    sections = tuple(resolve_section(section, variant_index) for section in workbook.sections)
    return VariantView(
        variant_index=variant_index,
        part_number=workbook.variants[variant_index].part_number,
        general=general,
        sections=sections,
    )
