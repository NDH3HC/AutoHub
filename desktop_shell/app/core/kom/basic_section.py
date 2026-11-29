"""Basic specification section: slide membership from title and section-number evidence, then block classification.

Membership uses only structural evidence on each slide. When the evidence is inconsistent, slides are kept as
unassigned raw blocks and the section is reported as PARTIALLY_PARSED; nothing is absorbed by guessing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.kom.models import BlockType, FieldConfidence, KoMContentBlock, KoMSectionResult, KoMWarning, SectionStatus, SectionType
from app.core.kom.table_classifier import classify_table
from app.core.pptx.pptx_detailed_models import SlideElements, SourceRef

_TITLE_KEY = re.compile(r"basicspecification")
_SECTION_NUMBER = re.compile(r"^\s*(\d{1,2})\s*[.)]\s*(.+)$")
_MAX_TITLE_LENGTH = 60


def _key(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


@dataclass(frozen=True, slots=True)
class SlideEvidence:
    slide_number: int
    has_title: bool
    section_numbers: tuple[str, ...]
    elements: SlideElements


def slide_evidence(elements: SlideElements) -> SlideEvidence:
    titled = any(
        _TITLE_KEY.search(_key(block.normalized_text)) and len(block.normalized_text) <= _MAX_TITLE_LENGTH
        for block in elements.text_blocks
    )
    numbers = tuple(
        sorted(
            {
                match.group(1)
                for block in elements.text_blocks
                if len(block.normalized_text) <= 90 and (match := _SECTION_NUMBER.match(block.normalized_text))
            }
        )
    )
    return SlideEvidence(elements.slide_number, titled, numbers, elements)


def select_basic_slides(evidence: tuple[SlideEvidence, ...]) -> tuple[tuple[int, ...], str]:
    """Return (member slides, note). A slide is a member when it carries the Basic title.

    Mixed section numbers across member slides are reported, not resolved, so the section stays partial.
    """
    members = tuple(item.slide_number for item in evidence if item.has_title)
    numbers = {n for item in evidence if item.has_title for n in item.section_numbers}
    if not members:
        return (), "no_title"
    if len(numbers) > 1:
        return members, "mixed_section_numbers"
    return members, "consistent"


_EXCLUDED_LAYOUTS = frozenset({"timing-strip", "timing-grid", "schedule-axis"})


def classify_blocks(elements: SlideElements, original_title: str) -> tuple[KoMContentBlock, ...]:
    blocks: list[KoMContentBlock] = []
    for table in elements.tables:
        shape = classify_table(table)
        if shape.layout_type in _EXCLUDED_LAYOUTS:
            continue
        raw = tuple(
            tuple(table.cell(r, c).normalized_text for c in range(table.columns)) for r in range(table.rows)
        )
        merged = table.merged_regions()
        warnings: tuple[KoMWarning, ...] = ()
        if shape.block_type is BlockType.GENERIC_TABLE:
            warnings = (
                KoMWarning(
                    code="GENERIC_BLOCK",
                    section=SectionType.BASIC_SPECIFICATION.value,
                    message="table kept as raw; structure not classified",
                    slide_number=elements.slide_number,
                ),
            )
        blocks.append(
            KoMContentBlock(
                block_type=shape.block_type,
                source=SourceRef(
                    slide_number=elements.slide_number,
                    shape_name=table.source.shape_name,
                    shape_id=table.source.shape_id,
                ),
                original_title=original_title,
                raw_rows=raw,
                layout_type=shape.layout_type,
                confidence=FieldConfidence.HIGH if shape.block_type is not BlockType.GENERIC_TABLE else FieldConfidence.LOW,
                warnings=warnings,
            )
        )
        if merged:
            blocks[-1] = _with_merge_note(blocks[-1], len(merged))
    return tuple(blocks)


def _with_merge_note(block: KoMContentBlock, count: int) -> KoMContentBlock:
    note = KoMWarning(
        code="MERGED_CELLS",
        section=SectionType.BASIC_SPECIFICATION.value,
        message=f"{count} merged region(s) kept as raw cells",
        slide_number=block.source.slide_number,
    )
    return KoMContentBlock(
        block_type=block.block_type,
        source=block.source,
        original_title=block.original_title,
        raw_text=block.raw_text,
        raw_rows=block.raw_rows,
        fields=block.fields,
        layout_type=block.layout_type,
        confidence=block.confidence,
        warnings=(*block.warnings, note),
    )


def build_basic_section(evidence: tuple[SlideEvidence, ...], original_title: str) -> KoMSectionResult:
    members, note = select_basic_slides(evidence)
    if not members:
        return KoMSectionResult(
            section_type=SectionType.BASIC_SPECIFICATION,
            status=SectionStatus.NOT_FOUND,
            message="Section not found in this KoM layout",
        )
    member_set = set(members)
    blocks: list[KoMContentBlock] = []
    for item in evidence:
        if item.slide_number in member_set:
            blocks.extend(classify_blocks(item.elements, original_title))
    warnings: list[KoMWarning] = []
    status = SectionStatus.PARSED
    if note == "mixed_section_numbers":
        status = SectionStatus.PARTIALLY_PARSED
        warnings.append(
            KoMWarning(
                code="MIXED_SECTION_NUMBERS",
                section=SectionType.BASIC_SPECIFICATION.value,
                message="section numbers differ across slides carrying the title; membership not confirmed",
            )
        )
    if not blocks:
        status = SectionStatus.NOT_FOUND
    elif all(block.block_type is BlockType.GENERIC_TABLE for block in blocks):
        status = SectionStatus.PARTIALLY_PARSED
    elif not any(block.fields for block in blocks):
        # Structured blocks exist but no normalized fields yet; PARSED requires validated normalized data.
        status = SectionStatus.PARTIALLY_PARSED
    return KoMSectionResult(
        section_type=SectionType.BASIC_SPECIFICATION,
        status=status,
        original_titles=(original_title,),
        blocks=tuple(blocks),
        source_slides=members,
        warnings=tuple(warnings),
    )
