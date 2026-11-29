"""Parsing of the embedded System Matrix and ECUID matrix sheets.

Sample facts (data/samples/SystemMatrix, six CR workbooks), used as the anchors below:
- The System Matrix sheet is named "System matrix..." or "システムマトリクス..." (names carry version suffixes).
- Variant part numbers sit on the header row above the matrix (e.g. "37820-5BF -A350-M6") from column F onward.
- Matrix rows: category code in column A (e.g. "A00", "E00"), description in column B, option code in C or D,
  marks ("O" or blank) in the variant columns.
- The ECUID matrix sheet is named "ECUID matrix"; its labels sit in columns A-F (some merged) and each variant's
  values sit in the columns to the right of the labels. Values such as "00" or "04" are kept as text.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.core.system_matrix.errors import SystemMatrixError
from app.core.system_matrix.models import (
    EcuIdField,
    EcuIdVariant,
    MatrixItem,
    MatrixVariant,
    MetadataRow,
    SectionOption,
    SectionValue,
    SystemMatrixSection,
)

MATRIX_PREFIXES = ("system matrix", "システムマトリクス")
ECUID_SHEET = "ecuid matrix"

_PART_NUMBER = re.compile(r"^\d{5}-[0-9A-Z]{2,4}\s*-")
_CATEGORY_CODE = re.compile(r"^[A-Z]\d{2}$")
_MATRIX_LABEL_COLUMNS = 6  # labels live in columns A-F; variant data starts after them
_HEADER_SEARCH_ROWS = 40


def normalize(value: Any) -> str:
    """Casefolded, whitespace-collapsed text; NFKC folds half-width kana and full-width spaces."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value))).strip().casefold()


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def is_matrix_sheet(name: str) -> bool:
    text = normalize(name)
    return any(text.startswith(prefix) for prefix in MATRIX_PREFIXES)


def is_ecuid_sheet(name: str) -> bool:
    return normalize(name) == ECUID_SHEET


@dataclass(frozen=True, slots=True)
class MatrixLayout:
    header_row: int
    columns: tuple[int, ...]


def _find_variant_header(grid: Any) -> MatrixLayout:
    """The header row with the most part-number cells to the right of the label block."""
    best: MatrixLayout | None = None
    last = min(grid.last_row, grid.first_row + _HEADER_SEARCH_ROWS)
    for row in range(grid.first_row, last + 1):
        columns = tuple(
            col
            for col in range(grid.first_col + _MATRIX_LABEL_COLUMNS - 1, grid.last_col + 1)
            if _PART_NUMBER.match(_text(grid.value(row, col)))
        )
        if columns and (best is None or len(columns) > len(best.columns)):
            best = MatrixLayout(row, columns)
    if best is None:
        raise SystemMatrixError("no variant columns were found in the System Matrix sheet")
    return best


def _category_column(grid: Any, layout: MatrixLayout) -> int:
    """The label column holding the most category codes (e.g. A00, E00, F47); its position varies by sample."""
    label_columns = range(grid.first_col, grid.first_col + _MATRIX_LABEL_COLUMNS)
    counts = {
        col: sum(
            1
            for row in range(layout.header_row + 1, grid.last_row + 1)
            if _CATEGORY_CODE.match(_text(grid.value(row, col)))
        )
        for col in label_columns
    }
    best = max(counts, key=counts.get)
    if counts[best] == 0:
        raise SystemMatrixError("no category column was found in the System Matrix sheet")
    return best


def _description_column(grid: Any, layout: MatrixLayout, category_col: int) -> int:
    """The label column, left of the variant columns, that holds the most distinct free text."""
    body = range(layout.header_row + 1, grid.last_row + 1)
    candidates = [col for col in range(grid.first_col, layout.columns[0]) if col != category_col]
    distinct = {
        col: {_text(grid.value(row, col)) for row in body if _text(grid.value(row, col))} for col in candidates
    }
    text_columns = [col for col in candidates if any(not _CATEGORY_CODE.match(v) for v in distinct[col])]
    if not text_columns:
        raise SystemMatrixError("no description column was found in the System Matrix sheet")
    return max(text_columns, key=lambda col: len(distinct[col]))


_OPTION_HEADER = "cond"
_OPTION_CODE = re.compile(r"^[A-Z0-9]{1,3}$")  # sample codes are single letters or short alphanumerics


def _option_column(grid: Any, layout: MatrixLayout) -> int | None:
    """The column whose label-block header is exactly COND, or None when absent or ambiguous.

    Sample facts: only the .xlsm workbooks carry this header (row 5: ITEM/NAME | COND | IND | FEATURE).
    Other headers (IND, New/Old DWG. No., part-number labels) are never treated as Option.
    """
    hits = [
        col
        for row in range(grid.first_row, layout.header_row + 1)
        for col in range(grid.first_col, layout.columns[0])
        if normalize(grid.value(row, col)) == _OPTION_HEADER
    ]
    hits += [
        col
        for row in range(layout.header_row + 1, min(grid.last_row, layout.header_row + _HEADER_SEARCH_ROWS) + 1)
        for col in range(grid.first_col, layout.columns[0])
        if normalize(grid.value(row, col)) == _OPTION_HEADER
    ]
    distinct_hits = set(hits)
    if len(distinct_hits) != 1:
        return None
    return next(iter(distinct_hits))


def parse_matrix(grid: Any) -> tuple[tuple[MatrixVariant, ...], tuple[MatrixItem, ...]]:
    """Variants and option rows of the System Matrix sheet. `option` is None unless a COND header is found."""
    layout = _find_variant_header(grid)
    category_col = _category_column(grid, layout)
    description_col = _description_column(grid, layout, category_col)
    option_col = _option_column(grid, layout)
    option_cols = (option_col,) if option_col is not None else ()
    variants = tuple(
        MatrixVariant(column=_column_letter(col), part_number=_text(grid.value(layout.header_row, col)))
        for col in layout.columns
    )
    items: list[MatrixItem] = []
    category = ""
    body_start = next(
        (
            row
            for row in range(layout.header_row + 1, grid.last_row + 1)
            if _CATEGORY_CODE.match(_text(grid.value(row, category_col)))
        ),
        grid.last_row + 1,
    )
    for row in range(body_start, grid.last_row + 1):
        # The category is written once per block; option rows below it inherit it.
        category = _text(grid.value(row, category_col)) or category
        description = _text(grid.value(row, description_col))
        option = next(
            (
                text
                for col in option_cols
                if _OPTION_CODE.match(text := _text(grid.value(row, col)))
            ),
            None,
        )
        marks = tuple(_text(grid.merged_value(row, col)) for col in layout.columns)
        if not (description or option) or not any(marks):
            continue
        items.append(
            MatrixItem(excel_row=row, category=category, description=description, option=option, marks=marks)
        )
    return variants, tuple(items)


_AUX_CODE = re.compile(r"^\d{1,3}$")
# Confirmed selection markers in option cells. Anything else (e.g. NY, part numbers, codes) is raw data, not a selection.
SELECTION_MARKERS = frozenset({"O"})


def resolve_section(section: SystemMatrixSection, variant_index: int) -> SectionValue:
    """The value of `section` for one variant: every confirmed selection kept, None when none is confirmed."""
    selected = [
        option
        for option in section.options
        if option.values_by_variant[variant_index] in SELECTION_MARKERS
    ]
    selected_values = tuple(option.label for option in selected)
    return SectionValue(
        section_code=section.code,
        section_name=section.name,
        selected_value=selected_values[0] if len(selected_values) == 1 else None,
        selected_values=selected_values,
        auxiliary_code=selected[0].auxiliary_code if len(selected) == 1 else None,
        source_rows=tuple(option.source_row for option in selected),
    )


def _section_name_column(grid: Any, layout: MatrixLayout) -> int:
    """The label column holding the most descriptive text in section rows (the section name, e.g. DOOR TYPE)."""
    label_columns = range(grid.first_col, layout.columns[0])
    best, best_count = grid.first_col + 1, -1
    for col in label_columns:
        count = sum(
            1
            for row in range(layout.header_row + 1, grid.last_row + 1)
            if _text(grid.value(row, col)) and not _CATEGORY_CODE.match(_text(grid.value(row, col)))
            and _has_code(grid, row, layout)
        )
        if count > best_count:
            best, best_count = col, count
    return best


def _has_code(grid: Any, row: int, layout: MatrixLayout) -> bool:
    return any(_CATEGORY_CODE.match(_text(grid.value(row, col))) for col in range(grid.first_col, layout.columns[0]))


def _section_code(grid: Any, row: int, layout: MatrixLayout) -> str | None:
    for col in range(grid.first_col, layout.columns[0]):
        text = _text(grid.value(row, col))
        if _CATEGORY_CODE.match(text):
            return text
    return None


def parse_sections(grid: Any) -> tuple[SystemMatrixSection, ...]:
    """Generic sections of the System Matrix, each with its option rows and raw per-variant values.

    A section starts at a row that carries a category code and a non-code name in the label block, and runs until
    the next such row. The section name identifies the section; the code is kept as metadata only.
    """
    layout = _find_variant_header(grid)
    name_col = _section_name_column(grid, layout)
    header_rows = [
        row
        for row in range(layout.header_row + 1, grid.last_row + 1)
        if _has_code(grid, row, layout)
        and _text(grid.value(row, name_col))
        and not _CATEGORY_CODE.match(_text(grid.value(row, name_col)))
    ]
    sections: list[SystemMatrixSection] = []
    for index, header_row in enumerate(header_rows):
        end = header_rows[index + 1] if index + 1 < len(header_rows) else grid.last_row + 1
        name = _text(grid.value(header_row, name_col))
        options = []
        for row in range(header_row + 1, end):
            label = _text(grid.value(row, name_col))
            if not label:
                continue
            values = tuple(_text(grid.merged_value(row, col)) for col in layout.columns)
            options.append(
                SectionOption(
                    label=label,
                    auxiliary_code=_aux_code(grid, row, layout, name_col),
                    source_row=row,
                    values_by_variant=values,
                )
            )
        sections.append(
            SystemMatrixSection(
                code=_section_code(grid, header_row, layout),
                name=name,
                normalized_name=normalize(name),
                source_row=header_row,
                options=tuple(options),
            )
        )
    return tuple(sections)


# Header rows that are variant metadata: the part-number rows (量産部番, 試作部番), destination (仕向け) and represented
# country (代表国). Other header-block rows are notes, titles or the option-table header (e.g. FEATURE) and are excluded.
_HEADER_METADATA_LABELS = frozenset({"量産部番", "試作部番", "仕向け", "代表国"})


def parse_metadata(grid: Any, sections: tuple[SystemMatrixSection, ...]) -> tuple[tuple[MetadataRow, ...], tuple[MetadataRow, ...]]:
    """Labelled metadata rows above the first section (header) and below the last section's options (footer).

    Metadata is kept separate from sections: a row here is never an option. Header rows are read between the
    variant header row and the first section; footer rows start after the last option row of the last section.
    Only rows with a label and at least one non-empty variant value are kept. Values are raw text.
    """
    layout = _find_variant_header(grid)
    label_columns = range(grid.first_col, layout.columns[0])

    def rows(start: int, end: int) -> tuple[MetadataRow, ...]:
        found: list[MetadataRow] = []
        for row in range(start, end):
            # The rightmost label cell names the field; labels to its left give its group (e.g. 量産部番 / 試作部番).
            texts = [_text(grid.value(row, col)) for col in label_columns]
            texts = [text for text in texts if text]
            values = tuple(_text(grid.merged_value(row, col)) for col in layout.columns)
            if not texts or not any(values):
                continue
            found.append(
                MetadataRow(
                    label=texts[-1],
                    group=" ".join(texts[:-1]) or None,
                    source_row=row,
                    values_by_variant=values,
                )
            )
        return tuple(found)

    first_section_row = sections[0].source_row if sections else grid.last_row + 1
    header = tuple(
        row
        for row in rows(grid.first_row, min(first_section_row, grid.last_row + 1))
        if normalize(row.label) in {normalize(label) for label in _HEADER_METADATA_LABELS}
    )
    if sections and sections[-1].options:
        footer_start = max(option.source_row for option in sections[-1].options) + 1
    else:
        footer_start = (sections[-1].source_row + 1) if sections else grid.last_row + 1
    footer = rows(footer_start, grid.last_row + 1)
    return header, footer


def _aux_code(grid: Any, row: int, layout: MatrixLayout, name_col: int) -> str | None:
    """A short numeric code in the label block, to the right of the name; None when absent."""
    for col in range(name_col + 1, layout.columns[0]):
        text = _text(grid.value(row, col))
        if _AUX_CODE.match(text):
            return text
    return None


def _column_letter(number: int) -> str:
    name = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def parse_ecuid(grid: Any) -> tuple[EcuIdVariant, ...]:
    """Each variant column of the ECUID matrix with its labelled values, read label by label."""
    layout = _find_variant_header(grid)
    label_column = grid.first_col + _MATRIX_LABEL_COLUMNS - 1
    labelled_rows = [
        row
        for row in range(layout.header_row + 1, grid.last_row + 1)
        if _text(grid.value(row, label_column)) or _text(grid.value(row, label_column - 1))
    ]
    variants = []
    for col in layout.columns:
        fields = []
        for row in labelled_rows:
            label = _text(grid.value(row, label_column)) or _text(grid.value(row, label_column - 1))
            value = _text(grid.merged_value(row, col))
            if label and value:
                fields.append(EcuIdField(label=label, value=value))
        variants.append(
            EcuIdVariant(
                column=_column_letter(col),
                part_number=_text(grid.value(layout.header_row, col)),
                fields=tuple(fields),
            )
        )
    return tuple(variants)
