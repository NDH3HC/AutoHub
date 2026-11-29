"""Assemble the Regulations & Hardware section result from detected candidates and layout normalizers.

Status follows completeness: PARSED only when every detected block normalizes with entries; PARTIALLY_PARSED when
some blocks normalize and others remain unsupported; NOT_FOUND when no candidate reaches detection.
"""

from __future__ import annotations

from app.core.kom.models import (
    BlockType,
    FieldConfidence,
    KoMContentBlock,
    KoMSectionResult,
    KoMWarning,
    SectionStatus,
    SectionType,
)
from app.core.kom.regulation_layouts import RegulationTable, normalize_pivoted, normalize_row_oriented
from app.core.kom.regulations import RegulationDetection
from app.core.pptx.pptx_detailed_models import DetailedTableInfo, SourceRef

_SECTION = SectionType.REGULATIONS_AND_HARDWARE.value


def _layout_of(table: DetailedTableInfo) -> str | None:
    """Pivoted: a 'Project' label in row 0 with variant columns. Row-oriented: a header row with a label column."""
    first_row = [table.cell(0, c).normalized_text for c in range(table.columns)]
    if any(text.lower() == "project" for text in first_row) and table.rows >= 3:
        return "PIVOTED"
    if table.columns == 2 and table.rows >= 2 and first_row[0] and first_row[1]:
        return "ROW_ORIENTED"
    return None


def _block_for(table: DetailedTableInfo, original_title: str) -> tuple[KoMContentBlock, RegulationTable | None]:
    layout = _layout_of(table)
    source = SourceRef(slide_number=table.source.slide_number, shape_name=table.source.shape_name, shape_id=table.source.shape_id)
    if layout == "PIVOTED":
        normalized = normalize_pivoted(table)
    elif layout == "ROW_ORIENTED":
        normalized = normalize_row_oriented(table)
    else:
        normalized = None

    entries_ok = normalized is not None and len(normalized.entries) > 0
    block_type = BlockType.PIVOTED_TABLE if layout == "PIVOTED" else BlockType.ROW_TABLE
    if not entries_ok:
        block_type = BlockType.GENERIC_TABLE
    warnings: tuple[KoMWarning, ...] = ()
    if not entries_ok:
        warnings = (
            KoMWarning(
                code="REGULATION_LAYOUT_UNSUPPORTED",
                section=_SECTION,
                message="table matched regulation signals but no confirmed layout; raw table kept",
                slide_number=table.source.slide_number,
            ),
        )
    raw_rows = tuple(tuple(table.cell(r, c).normalized_text for c in range(table.columns)) for r in range(table.rows))
    block = KoMContentBlock(
        block_type=block_type,
        source=source,
        original_title=original_title,
        raw_rows=raw_rows,
        layout_type=layout or "unsupported",
        confidence=FieldConfidence.HIGH if entries_ok else FieldConfidence.LOW,
        warnings=warnings,
    )
    return block, normalized if entries_ok else None


def assemble_regulations(detection: RegulationDetection) -> tuple[KoMSectionResult, dict[str, RegulationTable]]:
    """Return the section result and the normalized tables keyed by 'slide:shape' for typed access."""
    if not detection.candidates:
        return (
            KoMSectionResult(
                section_type=SectionType.REGULATIONS_AND_HARDWARE,
                status=SectionStatus.NOT_FOUND,
                warnings=(),
                message="Section not found in this KoM layout",
            ),
            {},
        )

    blocks: list[KoMContentBlock] = []
    normalized_tables: dict[str, RegulationTable] = {}
    titles: list[str] = []
    for candidate in detection.candidates:
        title = candidate.title or "semantic header match"
        if candidate.title:
            titles.append(candidate.title)
        block, normalized = _block_for(candidate.table, title)
        blocks.append(block)
        if normalized is not None:
            normalized_tables[f"{candidate.slide_number}:{candidate.table.source.shape_name}"] = normalized

    unsupported = [b for b in blocks if b.block_type is BlockType.GENERIC_TABLE]
    if unsupported:
        status = SectionStatus.PARTIALLY_PARSED if normalized_tables else SectionStatus.FOUND_BUT_UNSUPPORTED
    else:
        status = SectionStatus.PARSED

    section_warnings = tuple(w for b in blocks for w in b.warnings)
    return (
        KoMSectionResult(
            section_type=SectionType.REGULATIONS_AND_HARDWARE,
            status=status,
            original_titles=tuple(dict.fromkeys(titles)),
            blocks=tuple(blocks),
            source_slides=tuple(sorted({c.slide_number for c in detection.candidates})),
            warnings=section_warnings,
        ),
        normalized_tables,
    )
