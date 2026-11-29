"""Typed models for the System Matrix and its ECUID matrix. No I/O, no Qt.

Identifiers, part numbers and option codes are strings: leading zeros such as "00" or "04" are data.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MatrixVariant:
    """One variant column of the System Matrix, identified by its part number."""

    column: str
    part_number: str


@dataclass(frozen=True, slots=True)
class MatrixItem:
    """One option row of the System Matrix: category, description, option and per-variant marks.

    `option` is None when the workbook has no reliable Option (COND) header, or the row has no value.
    """

    excel_row: int
    category: str
    description: str
    option: str | None
    marks: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SectionOption:
    """One candidate row under a section: its descriptive label, auxiliary code and raw marks per variant.

    `values_by_variant` keeps the raw cell text for every variant column ("" when blank), so the
    section -> option -> variant relationship is never flattened away.
    """

    label: str
    auxiliary_code: str | None
    source_row: int
    values_by_variant: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SystemMatrixSection:
    """A blue section of the System Matrix. The name identifies it; the code is metadata, not the identifier."""

    code: str | None
    name: str
    normalized_name: str
    source_row: int
    options: tuple[SectionOption, ...]


@dataclass(frozen=True, slots=True)
class SectionValue:
    """The resolved value of one section for one variant.

    `selected_value` is set only when exactly one option is confirmed selected; it is None otherwise.
    `selected_values` keeps every confirmed selection, in row order, so multiple selections are never collapsed.
    """

    section_code: str | None
    section_name: str
    selected_value: str | None
    selected_values: tuple[str, ...]
    auxiliary_code: str | None
    source_rows: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class MetadataRow:
    """One labelled metadata row (e.g. HARD TYPE, SS-ID) with its raw value per variant, in variant order."""

    label: str
    group: str | None
    source_row: int
    values_by_variant: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EcuIdField:
    """One labelled value of the ECUID matrix for one variant."""

    label: str
    value: str


@dataclass(frozen=True, slots=True)
class EcuIdVariant:
    """One variant column of the ECUID matrix with its labelled fields."""

    column: str
    part_number: str
    fields: tuple[EcuIdField, ...]


@dataclass(frozen=True, slots=True)
class SystemMatrixWorkbook:
    """A CR workbook's System Matrix: the matrix, its generic sections and, when present, the ECUID matrix."""

    cr_name: str
    embedded_name: str
    variants: tuple[MatrixVariant, ...]
    items: tuple[MatrixItem, ...]
    ecu_ids: tuple[EcuIdVariant, ...]
    warnings: tuple[str, ...] = ()
    sections: tuple[SystemMatrixSection, ...] = ()
    header_metadata: tuple[MetadataRow, ...] = ()
    footer_metadata: tuple[MetadataRow, ...] = ()

    @property
    def categories(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.category for item in self.items if item.category))
