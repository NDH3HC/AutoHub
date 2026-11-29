"""Assemble the Basic specification section result: normalized fields, label/value pairs, memberships, and status.

Status: PARSED only when normalized content exists, no candidate slide is AMBIGUOUS, and no table is unsupported.
Otherwise PARTIALLY_PARSED when any normalized content exists, NOT_FOUND when none exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.kom.basic_fields import (
    BasicField,
    BasicLabelValue,
    normalize_label_value,
    normalize_variant_matrix,
)
from app.core.kom.basic_membership import Membership, MembershipDecision
from app.core.kom.basic_section import SlideEvidence
from app.core.kom.models import BlockType, SectionStatus, SectionType
from app.core.kom.table_classifier import classify_table
from app.core.pptx.pptx_detailed_models import DetailedTableInfo


@dataclass(frozen=True, slots=True)
class BasicBlock:
    block_type: BlockType
    slide_number: int
    shape_name: str
    layout_type: str
    raw_rows: tuple[tuple[str, ...], ...]
    fields: tuple[BasicField, ...] = ()
    label_values: tuple[BasicLabelValue, ...] = ()
    variant_keys: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BasicSectionResult:
    section_type: SectionType
    status: SectionStatus
    blocks: tuple[BasicBlock, ...]
    memberships: tuple[MembershipDecision, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _raw(table: DetailedTableInfo) -> tuple[tuple[str, ...], ...]:
    return tuple(
        tuple(table.cell(r, c).normalized_text for c in range(table.columns)) for r in range(table.rows)
    )


def _block(table: DetailedTableInfo, slide: int) -> BasicBlock | None:
    shape = classify_table(table)
    raw = _raw(table)
    if shape.block_type is BlockType.VARIANT_MATRIX:
        result = normalize_variant_matrix(table)
        return BasicBlock(
            BlockType.VARIANT_MATRIX, slide, table.source.shape_name, shape.layout_type, raw,
            fields=result.fields, variant_keys=result.variant_keys, warnings=result.warnings,
        )
    if shape.block_type is BlockType.LABEL_VALUE:
        result = normalize_label_value(table)
        return BasicBlock(
            BlockType.LABEL_VALUE, slide, table.source.shape_name, shape.layout_type, raw,
            label_values=result.label_values,
        )
    if shape.layout_type in {"timing-strip", "timing-grid", "schedule-axis"}:
        return None
    return BasicBlock(
        shape.block_type, slide, table.source.shape_name, shape.layout_type, raw,
        warnings=(f"{shape.block_type.value} kept as raw table; no normalization",),
    )


def assemble_basic(
    evidence: tuple[SlideEvidence, ...], memberships: tuple[MembershipDecision, ...]
) -> BasicSectionResult:
    included = {d.slide_number for d in memberships if d.decision is Membership.INCLUDED}
    ambiguous = [d.slide_number for d in memberships if d.decision is Membership.AMBIGUOUS]
    blocks: list[BasicBlock] = []
    unsupported = 0
    for item in evidence:
        if item.slide_number not in included:
            continue
        for table in item.elements.tables:
            block = _block(table, item.slide_number)
            if block is None:
                continue
            # A block with no normalized content is unsupported for PARSED purposes, whatever its table class.
            if not (block.fields or block.label_values):
                unsupported += 1
            blocks.append(block)

    warnings: list[str] = []
    if ambiguous:
        warnings.append(f"membership ambiguous on slide(s) {', '.join(str(n) for n in ambiguous)}")
    if unsupported:
        warnings.append(f"{unsupported} table(s) kept raw; no normalization")

    normalized = [b for b in blocks if b.fields or b.label_values]
    if not normalized:
        status = SectionStatus.NOT_FOUND if not blocks else SectionStatus.FOUND_BUT_UNSUPPORTED
    elif ambiguous or unsupported:
        status = SectionStatus.PARTIALLY_PARSED
    else:
        status = SectionStatus.PARSED
    return BasicSectionResult(
        section_type=SectionType.BASIC_SPECIFICATION,
        status=status,
        blocks=tuple(blocks),
        memberships=memberships,
        warnings=tuple(warnings),
    )
