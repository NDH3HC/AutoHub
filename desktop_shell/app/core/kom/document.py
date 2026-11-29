"""Assemble one KoM document from section results. One section's failure never fails the document.

Each section carries exactly one status. An encrypted source is not corrupt and not missing: every section that cannot be
inspected is ENCRYPTED_UNVERIFIED, never NOT_FOUND. No password is requested, guessed, stored, or logged here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.core.kom.models import SectionStatus, SectionType


class SourceState(str, Enum):
    READABLE = "READABLE"
    ENCRYPTED = "ENCRYPTED"


@dataclass(frozen=True, slots=True)
class SectionOutcome:
    section_type: SectionType
    status: SectionStatus
    source_slides: tuple[int, ...] = ()
    message: str = ""
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class KoMDocumentResult:
    source_name: str
    source_state: SourceState
    sections: tuple[SectionOutcome, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def status_of(self, section_type: SectionType) -> SectionStatus:
        for outcome in self.sections:
            if outcome.section_type is section_type:
                return outcome.status
        raise KeyError(section_type.value)


REQUIRED_SECTIONS = (
    SectionType.SCOPE,
    SectionType.BASIC_SPECIFICATION,
    SectionType.REGULATIONS_AND_HARDWARE,
    SectionType.EMS_COMPONENTS,
    SectionType.FUNCTIONS_AND_VARIANTS,
)

_ENCRYPTED_MESSAGE = "Presentation is encrypted; this section could not be verified without the decrypted file."
_ENCRYPTED_WARNING = "source is encrypted; section verification unavailable"


def assemble_encrypted(source_name: str) -> KoMDocumentResult:
    """Every section is ENCRYPTED_UNVERIFIED. Nothing is inferred, guessed, or marked NOT_FOUND."""
    sections = tuple(
        SectionOutcome(
            section_type=section,
            status=SectionStatus.ENCRYPTED_UNVERIFIED,
            message=_ENCRYPTED_MESSAGE,
            warnings=(_ENCRYPTED_WARNING,),
        )
        for section in REQUIRED_SECTIONS
    )
    return KoMDocumentResult(
        source_name=source_name,
        source_state=SourceState.ENCRYPTED,
        sections=sections,
        warnings=(_ENCRYPTED_WARNING,),
    )


def assemble_readable(source_name: str, outcomes: dict[SectionType, SectionOutcome]) -> KoMDocumentResult:
    """Combine per-section outcomes. A section with no outcome is a wiring fault, reported as ERROR; a parser that ran
    and found nothing must supply NOT_FOUND itself."""
    sections: list[SectionOutcome] = []
    warnings: list[str] = []
    for section in REQUIRED_SECTIONS:
        outcome = outcomes.get(section)
        if outcome is None:
            outcome = SectionOutcome(
                section_type=section,
                status=SectionStatus.ERROR,
                message="Section outcome was not produced (internal assembly fault).",
            )
        sections.append(outcome)
        warnings.extend(outcome.warnings)
    return KoMDocumentResult(
        source_name=source_name,
        source_state=SourceState.READABLE,
        sections=tuple(sections),
        warnings=tuple(warnings),
    )
