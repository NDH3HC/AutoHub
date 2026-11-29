"""Typed KoM models. Every value keeps its source text, slide, and extraction method; unresolved is explicit, never empty."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.core.pptx.pptx_detailed_models import SourceRef


class SectionType(str, Enum):
    SCOPE = "scope"
    BASIC_SPECIFICATION = "basic_specification"
    REGULATIONS_AND_HARDWARE = "regulations_and_hardware"
    EMS_COMPONENTS = "ems_components"
    FUNCTIONS_AND_VARIANTS = "functions_and_variants"


class SectionStatus(str, Enum):
    PARSED = "PARSED"
    PARTIALLY_PARSED = "PARTIALLY_PARSED"
    NOT_FOUND = "NOT_FOUND"
    FOUND_BUT_UNSUPPORTED = "FOUND_BUT_UNSUPPORTED"
    ENCRYPTED_UNVERIFIED = "ENCRYPTED_UNVERIFIED"
    ERROR = "ERROR"


class BlockType(str, Enum):
    FREE_TEXT = "FREE_TEXT"
    LABEL_VALUE = "LABEL_VALUE"
    ROW_TABLE = "ROW_TABLE"
    VARIANT_MATRIX = "VARIANT_MATRIX"
    PIVOTED_TABLE = "PIVOTED_TABLE"
    GENERIC_TABLE = "GENERIC_TABLE"


class FieldConfidence(str, Enum):
    EXPLICIT = "explicit"
    HIGH = "high"
    LOW = "low"
    FALLBACK = "fallback"


@dataclass(frozen=True, slots=True)
class KoMFieldCandidate:
    """One value for one field with its evidence. `value` is the normalized value, `display` the source text."""

    field_name: str
    display: str
    value: str | int | float | None
    source: SourceRef | None
    extraction_method: str
    confidence: FieldConfidence
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class KoMWarning:
    code: str
    section: str
    message: str
    slide_number: int | None = None


@dataclass(frozen=True, slots=True)
class KoMContentBlock:
    """One block of a section; raw text or cells are kept for display even when parsing is partial."""

    block_type: BlockType
    source: SourceRef
    original_title: str
    raw_text: str = ""
    raw_rows: tuple[tuple[str, ...], ...] = ()
    fields: tuple[KoMFieldCandidate, ...] = ()
    layout_type: str = ""
    confidence: FieldConfidence = FieldConfidence.LOW
    warnings: tuple[KoMWarning, ...] = ()


@dataclass(frozen=True, slots=True)
class KoMSectionResult:
    section_type: SectionType
    status: SectionStatus
    original_titles: tuple[str, ...] = ()
    blocks: tuple[KoMContentBlock, ...] = ()
    source_slides: tuple[int, ...] = ()
    warnings: tuple[KoMWarning, ...] = ()
    message: str = ""


@dataclass(frozen=True, slots=True)
class KoMSectionVerification:
    sample_name: str
    section_type: SectionType
    status: SectionStatus
    selected_slides: tuple[int, ...] = ()
    notes: str = ""


@dataclass(frozen=True, slots=True)
class KoMDocument:
    source_name: str
    sections: tuple[KoMSectionResult, ...]
    general_fields: tuple[KoMFieldCandidate, ...] = ()
    warnings: tuple[KoMWarning, ...] = ()
    conflicts: tuple[KoMWarning, ...] = ()
    verification: tuple[KoMSectionVerification, ...] = field(default_factory=tuple)
