"""Load one KoM presentation into a document: open, classify encryption, run each section, merge the Overview.

Qt-free. The caller passes a progress callback that receives stage names; no slide text is stored or logged here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.core.kom.basic_membership import decide_membership
from app.core.kom.basic_result import BasicSectionResult, assemble_basic
from app.core.kom.basic_section import slide_evidence
from app.core.kom.document import (
    KoMDocumentResult,
    SectionOutcome,
    assemble_encrypted,
    assemble_readable,
)
from app.core.kom.models import SectionStatus, SectionType
from app.core.kom.ems_components import EmsTable, is_ems_table, normalize_ems
from app.core.kom.functions_matrix import FunctionsMatrix, is_functions_title, normalize_functions
from app.core.kom.overview import OverviewField, build_overview, scope_candidates
from app.core.kom.regulation_layouts import RegulationTable
from app.core.kom.regulation_section import assemble_regulations
from app.core.kom.regulations import detect as detect_regulations
from app.core.kom.scope_section import ScopeResult, build_scope
from app.core.pptx.pptx_errors import PresentationPasswordRequiredError
from app.core.pptx.pptx_handler import PptxHandler

ProgressFn = Callable[[str], None]

STAGES = (
    "Reading KoM presentation...",
    "Inspecting slides...",
    "Reading Scope...",
    "Reading Basic specification...",
    "Reading regulations...",
    "Reading EMS components...",
    "Reading ECU variants...",
    "Assembling KoM information...",
)


@dataclass(frozen=True, slots=True)
class KoMLoadResult:
    document: KoMDocumentResult
    scope: ScopeResult | None = None
    basic: BasicSectionResult | None = None
    ems: tuple[EmsTable, ...] = ()
    functions: tuple[FunctionsMatrix, ...] = ()
    regulations: tuple[RegulationTable, ...] = ()
    overview: dict[str, OverviewField] = field(default_factory=dict)
    source_name: str = ""


def _noop(_stage: str) -> None:
    return None


def _scope_outcome(scope: ScopeResult) -> SectionOutcome:
    return SectionOutcome(
        section_type=SectionType.SCOPE,
        status=scope.status,
        source_slides=scope.source_slides,
        warnings=scope.warnings,
        message="Section not found in this KoM layout" if scope.status is SectionStatus.NOT_FOUND else "",
    )


def _basic_outcome(basic: BasicSectionResult) -> SectionOutcome:
    slides = tuple(sorted({b.slide_number for b in basic.blocks}))
    return SectionOutcome(
        section_type=SectionType.BASIC_SPECIFICATION,
        status=basic.status,
        source_slides=slides,
        warnings=basic.warnings,
        message="Section not found in this KoM layout" if basic.status is SectionStatus.NOT_FOUND else "",
    )


def _ems_outcome(tables: tuple[EmsTable, ...]) -> SectionOutcome:
    components = [c for t in tables for c in t.components]
    if not tables:
        return SectionOutcome(
            section_type=SectionType.EMS_COMPONENTS,
            status=SectionStatus.NOT_FOUND,
            message="Section not found in this KoM layout",
        )
    slides = tuple(sorted({t.slide_number for t in tables}))
    status = SectionStatus.PARSED if components else SectionStatus.PARTIALLY_PARSED
    return SectionOutcome(section_type=SectionType.EMS_COMPONENTS, status=status, source_slides=slides)


def _functions_outcome(matrices: tuple[FunctionsMatrix, ...]) -> SectionOutcome:
    if not matrices:
        return SectionOutcome(
            section_type=SectionType.FUNCTIONS_AND_VARIANTS,
            status=SectionStatus.NOT_FOUND,
            message="Section not found in this KoM layout",
        )
    slides = tuple(sorted({m.slide_number for m in matrices}))
    has_data = any(m.variants and m.cells for m in matrices)
    status = SectionStatus.PARSED if has_data else SectionStatus.PARTIALLY_PARSED
    return SectionOutcome(section_type=SectionType.FUNCTIONS_AND_VARIANTS, status=status, source_slides=slides)


def load_kom(path: str | Path, progress: ProgressFn = _noop) -> KoMLoadResult:
    """Parse one presentation. Raises PresentationPasswordRequiredError only for an encrypted source (handled by caller)."""
    source = Path(path)
    progress(STAGES[0])
    try:
        handler = PptxHandler.open(source)
    except PresentationPasswordRequiredError:
        return KoMLoadResult(document=assemble_encrypted(source.name), source_name=source.name)

    with handler:
        progress(STAGES[1])
        count = handler.slide_count()
        slides = tuple(handler.get_slide_elements_detailed(n) for n in range(1, count + 1))

    progress(STAGES[2])
    scope = build_scope(slides)

    progress(STAGES[3])
    evidence = tuple(slide_evidence(s) for s in slides)
    basic = assemble_basic(evidence, decide_membership(evidence))

    progress(STAGES[4])
    regs_section, normalized_regs = assemble_regulations(detect_regulations(slides))

    progress(STAGES[5])
    ems = tuple(normalize_ems(t) for s in slides for t in s.tables if is_ems_table(t))

    progress(STAGES[6])
    functions = tuple(
        normalize_functions(t)
        for s in slides
        if any(is_functions_title(b.normalized_text) for b in s.text_blocks)
        for t in s.tables[:1]
    )

    progress(STAGES[7])
    outcomes = {
        SectionType.SCOPE: _scope_outcome(scope),
        SectionType.BASIC_SPECIFICATION: _basic_outcome(basic),
        SectionType.REGULATIONS_AND_HARDWARE: SectionOutcome(
            section_type=SectionType.REGULATIONS_AND_HARDWARE,
            status=regs_section.status,
            source_slides=regs_section.source_slides,
            warnings=tuple(w.message for w in regs_section.warnings),
            message=regs_section.message,
        ),
        SectionType.EMS_COMPONENTS: _ems_outcome(ems),
        SectionType.FUNCTIONS_AND_VARIANTS: _functions_outcome(functions),
    }
    document = assemble_readable(source.name, outcomes)
    overview = build_overview(scope_candidates(scope.candidates))
    return KoMLoadResult(
        document=document,
        scope=scope,
        basic=basic,
        ems=ems,
        functions=functions,
        regulations=tuple(normalized_regs.values()),
        overview=overview,
        source_name=source.name,
    )
