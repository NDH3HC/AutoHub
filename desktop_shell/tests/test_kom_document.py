"""KoM document assembly: statuses per section, encrypted source handling, partial results, Scope conflict and Market.

Synthetic inputs are used for the document rules. Sample-backed Scope checks run only when the sample folder exists.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.kom.document import (
    REQUIRED_SECTIONS,
    SectionOutcome,
    SourceState,
    assemble_encrypted,
    assemble_readable,
)
from app.core.kom.models import SectionStatus, SectionType
from app.core.kom.scope_section import build_scope
from app.core.pptx.pptx_handler import PptxHandler

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "KoM"
_SAMPLE_6SAA = "6SAA Development Requirement Document for Kick Off Meeting(rev5).pptx"
_SAMPLE_6SAAMMC = "6SAAMMC Development Requirement Document for Kick Off Meeting 20250127\u3000Toss.pptx"
_SAMPLE_62XS = "62XS Development Requirement Document for Kick Off Meeting Rev08_.pptx"


def _ok(section: SectionType, status: SectionStatus = SectionStatus.PARSED) -> SectionOutcome:
    return SectionOutcome(section_type=section, status=status, source_slides=(1,))


# --- encrypted source -------------------------------------------------------------------

def test_encrypted_source_marks_every_section_encrypted_unverified() -> None:
    document = assemble_encrypted("encrypted.pptx")
    assert document.source_state is SourceState.ENCRYPTED
    assert {s.section_type for s in document.sections} == set(REQUIRED_SECTIONS)
    assert all(s.status is SectionStatus.ENCRYPTED_UNVERIFIED for s in document.sections)


def test_encrypted_source_never_marks_a_section_not_found_or_error() -> None:
    document = assemble_encrypted("encrypted.pptx")
    statuses = {s.status for s in document.sections}
    assert SectionStatus.NOT_FOUND not in statuses
    assert SectionStatus.ERROR not in statuses


def test_encrypted_source_is_not_described_as_corrupt() -> None:
    document = assemble_encrypted("encrypted.pptx")
    text = " ".join(w for w in document.warnings) + " ".join(s.message for s in document.sections)
    assert "corrupt" not in text.lower()
    assert "encrypted" in text.lower()


def test_encrypted_source_messages_do_not_request_or_expose_a_password() -> None:
    document = assemble_encrypted("encrypted.pptx")
    text = (" ".join(document.warnings) + " ".join(s.message for s in document.sections)).lower()
    assert "password" not in text
    assert "guess" not in text


# --- readable document and partial results ---------------------------------------------

def test_one_failed_section_does_not_fail_the_document() -> None:
    outcomes = {
        SectionType.SCOPE: _ok(SectionType.SCOPE),
        SectionType.BASIC_SPECIFICATION: _ok(SectionType.BASIC_SPECIFICATION, SectionStatus.PARTIALLY_PARSED),
        SectionType.REGULATIONS_AND_HARDWARE: _ok(SectionType.REGULATIONS_AND_HARDWARE),
        SectionType.EMS_COMPONENTS: SectionOutcome(SectionType.EMS_COMPONENTS, SectionStatus.ERROR, message="failed"),
        SectionType.FUNCTIONS_AND_VARIANTS: _ok(SectionType.FUNCTIONS_AND_VARIANTS),
    }
    document = assemble_readable("kom.pptx", outcomes)
    assert document.status_of(SectionType.EMS_COMPONENTS) is SectionStatus.ERROR
    assert document.status_of(SectionType.SCOPE) is SectionStatus.PARSED
    assert document.status_of(SectionType.FUNCTIONS_AND_VARIANTS) is SectionStatus.PARSED


def test_parser_not_found_stays_not_found_and_is_not_an_error() -> None:
    outcomes = {
        SectionType.REGULATIONS_AND_HARDWARE: SectionOutcome(
            SectionType.REGULATIONS_AND_HARDWARE, SectionStatus.NOT_FOUND, message="Section not found in this KoM layout"
        ),
    }
    document = assemble_readable("kom.pptx", outcomes)
    assert document.status_of(SectionType.REGULATIONS_AND_HARDWARE) is SectionStatus.NOT_FOUND


def test_missing_outcome_is_reported_as_internal_fault_error() -> None:
    document = assemble_readable("kom.pptx", {})
    assert document.status_of(SectionType.EMS_COMPONENTS) is SectionStatus.ERROR
    assert any("internal assembly fault" in s.message for s in document.sections)


def test_every_required_section_appears_exactly_once() -> None:
    document = assemble_readable("kom.pptx", {})
    types = [s.section_type for s in document.sections]
    assert types == list(REQUIRED_SECTIONS)


def test_section_warnings_are_collected_at_document_level() -> None:
    outcomes = {
        SectionType.BASIC_SPECIFICATION: SectionOutcome(
            SectionType.BASIC_SPECIFICATION,
            SectionStatus.PARTIALLY_PARSED,
            warnings=("membership ambiguous on slide(s) 31",),
        ),
    }
    document = assemble_readable("kom.pptx", outcomes)
    assert "membership ambiguous on slide(s) 31" in document.warnings


# --- Scope conflict and Market (synthetic scope text) ----------------------------------

def _scope_slide(text: str):
    from app.core.pptx.pptx_detailed_models import SlideElements, SourceRef, TextBlockInfo

    def block(raw: str, name: str) -> TextBlockInfo:
        return TextBlockInfo(
            source=SourceRef(slide_number=1, shape_name=name, shape_id=1),
            raw_text=raw,
            normalized_text=raw,
            left=0,
            top=0,
            width=1,
            height=1,
            group_depth=0,
            is_placeholder_title=False,
        )

    body = (
        "This material is the guideline for Bosch EMS components and the full-model development for below models "
        "which will be equipped with 1.2L DOHC 4-cylinder engine: 28MY 6SAA-MMC, engine and vehicle will be produced "
        "at a plant from Apr.2027. The contents herein shall be applied to the technical items of the consigned work "
        "and remain subject to the separate development contract for all terms and conditions."
    )
    jp = "委託開発適用範囲 量産される28MY 6SAA-MMC (12L GDI 4気筒） に適用する Bosch EMS部品、及び Model 開発の指針である。 " * 2
    return SlideElements(
        slide_number=1,
        text_blocks=(block("2. Scope of Development Work", "title"), block(body, "body"), block(jp, "jp")),
        tables=(),
    )


def test_scope_conflict_keeps_both_displacement_candidates_without_selection() -> None:
    result = build_scope((_scope_slide(""),))
    assert result.status is SectionStatus.PARTIALLY_PARSED
    assert len(result.conflicts) == 1
    conflict = result.conflicts[0]
    assert conflict.conflict_type == "VALUE_CONFLICT"
    assert conflict.field_name == "displacement"
    assert conflict.selected is None
    assert {c.value for c in conflict.candidates} == {1.2, 12.0}


def test_market_stays_unresolved_when_scope_states_none() -> None:
    result = build_scope((_scope_slide(""),))
    assert "market" in result.unresolved
    assert not any(c.field_name == "market" for c in result.candidates)


def test_contents_style_slide_with_title_only_is_not_a_scope_data_slide() -> None:
    from app.core.pptx.pptx_detailed_models import SlideElements, SourceRef, TextBlockInfo

    contents = TextBlockInfo(
        source=SourceRef(slide_number=2, shape_name="c", shape_id=2),
        raw_text="x",
        normalized_text="Purpose | Scope of Development Work | Basic specification | Regulations",
        left=0,
        top=0,
        width=1,
        height=1,
        group_depth=0,
        is_placeholder_title=False,
    )
    result = build_scope((SlideElements(slide_number=2, text_blocks=(contents,), tables=()),))
    assert result.status is SectionStatus.NOT_FOUND


# --- sample-backed --------------------------------------------------------------------

requires_samples = pytest.mark.skipif(
    not SAMPLES.is_dir(), reason=f"sample folder not available at the configured path: {SAMPLES}"
)


@requires_samples
def test_6saammc_sample_document_scope_has_displacement_conflict_and_market_unresolved() -> None:
    path = SAMPLES / _SAMPLE_6SAAMMC
    if not path.exists():
        pytest.skip("6SAAMMC sample not present")
    with PptxHandler.open(path) as handler:
        slides = tuple(handler.get_slide_elements_detailed(n) for n in range(1, handler.slide_count() + 1))
    result = build_scope(slides)
    assert result.conflicts and result.conflicts[0].conflict_type == "VALUE_CONFLICT"
    assert "market" in result.unresolved


@requires_samples
def test_6saa_sample_is_encrypted_and_document_marks_all_sections_unverified() -> None:
    path = SAMPLES / _SAMPLE_6SAA
    if not path.exists():
        pytest.skip("6SAA sample not present")
    from app.core.office import encrypted_office

    assert encrypted_office.is_encrypted(path)
    document = assemble_encrypted(path.name)
    assert all(s.status is SectionStatus.ENCRYPTED_UNVERIFIED for s in document.sections)


@requires_samples
def test_62xs_sample_scope_resolves_project_and_keeps_milestone_not_my() -> None:
    path = SAMPLES / _SAMPLE_62XS
    if not path.exists():
        pytest.skip("62XS sample not present")
    with PptxHandler.open(path) as handler:
        slides = tuple(handler.get_slide_elements_detailed(n) for n in range(1, handler.slide_count() + 1))
    result = build_scope(slides)
    names = {c.field_name for c in result.candidates}
    assert "milestone" in names
    assert "model_year" not in names
    project = next(c for c in result.candidates if c.field_name == "project_name")
    assert project.value == "62XS"
