"""KoM Overview merge: priority, same-tier conflicts, alternates, provenance, Market, milestone and unresolved values.

Synthetic candidates only. Sample-backed merges run only when the sample folder exists.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.kom.models import FieldConfidence, KoMFieldCandidate
from app.core.kom.overview import OverviewCandidate, Tier, build_overview, scope_candidates
from app.core.kom.scope_section import build_scope
from app.core.pptx.pptx_detailed_models import SourceRef
from app.core.pptx.pptx_handler import PptxHandler

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "KoM"
_SAMPLE_6SAAMMC = "6SAAMMC Development Requirement Document for Kick Off Meeting 20250127\u3000Toss.pptx"


def _cand(field: str, value, tier: Tier, label: str = "src", slide: int | None = 5) -> OverviewCandidate:
    return OverviewCandidate(
        field_name=field,
        display=str(value),
        value=value,
        tier=tier,
        source_slide=slide,
        source_label=label,
        confidence=FieldConfidence.EXPLICIT,
    )


# --- priority and selection -------------------------------------------------------------

def test_higher_tier_wins_and_lower_tier_does_not_override() -> None:
    overview = build_overview((
        _cand("project", "6SAA-MMC", Tier.SCOPE_EXPLICIT, "Scope"),
        _cand("project", "OTHER", Tier.BASIC, "Basic"),
    ))
    assert overview["project"].canonical_value == "6SAA-MMC"
    assert overview["project"].selection_reason.startswith("selected from tier SCOPE_EXPLICIT")


def test_lower_tier_alternate_is_kept_with_its_conflict_note() -> None:
    overview = build_overview((
        _cand("project", "6SAA-MMC", Tier.SCOPE_EXPLICIT, "Scope"),
        _cand("project", "6SAA", Tier.BASIC, "Basic"),
    ))
    field = overview["project"]
    assert field.canonical_value == "6SAA-MMC"
    assert any(a.value == "6SAA" for a in field.alternates)
    assert any("differs" in note for note in field.conflicts)


def test_filename_fallback_only_fills_when_nothing_else_exists() -> None:
    only_filename = build_overview((_cand("project", "fallback", Tier.FILENAME, "filename"),))
    assert only_filename["project"].canonical_value == "fallback"
    with_scope = build_overview((
        _cand("project", "scoped", Tier.SCOPE_EXPLICIT, "Scope"),
        _cand("project", "fallback", Tier.FILENAME, "filename"),
    ))
    assert with_scope["project"].canonical_value == "scoped"


# --- same-tier conflicts ----------------------------------------------------------------

def test_same_tier_disagreement_is_a_value_conflict_with_no_selection() -> None:
    overview = build_overview((
        _cand("displacement", 1.2, Tier.SCOPE_EXPLICIT, "Scope EN", slide=5),
        _cand("displacement", 12.0, Tier.SCOPE_EXPLICIT, "Scope JP", slide=5),
    ))
    field = overview["displacement"]
    assert field.canonical is None
    assert field.canonical_value is None
    assert "VALUE_CONFLICT" in field.selection_reason
    assert {a.value for a in field.alternates} == {1.2, 12.0}
    assert field.conflicts


def test_identical_values_from_two_sources_are_both_kept_as_alternates() -> None:
    overview = build_overview((
        _cand("cylinders", 4, Tier.SCOPE_EXPLICIT, "Scope EN", slide=5),
        _cand("cylinders", 4, Tier.SCOPE_EXPLICIT, "Scope JP", slide=5),
    ))
    field = overview["cylinders"]
    assert field.canonical_value == 4
    assert len(field.alternates) == 1


# --- Market and target country ----------------------------------------------------------

def test_market_stays_unresolved_when_no_reliable_source_provides_it() -> None:
    overview = build_overview((_cand("project", "P", Tier.SCOPE_EXPLICIT),))
    assert overview["market"].canonical is None
    assert overview["market"].canonical_value is None
    assert overview["market"].selection_reason == "no reliable candidate; left unresolved"


def test_target_country_is_never_mapped_to_market() -> None:
    # A target-country field has no Overview mapping, so it cannot become Market candidate by any route.
    mapped = scope_candidates((_scope_field("target_country", "Brazil"), _scope_field("market_hint", "Brazil")))
    assert not any(c.field_name == "market" for c in mapped)
    assert build_overview(mapped)["market"].canonical_value is None


# --- milestones and timing tokens -------------------------------------------------------

def _scope_field(name: str, value, confidence=FieldConfidence.EXPLICIT) -> KoMFieldCandidate:
    return KoMFieldCandidate(
        field_name=name,
        display=str(value),
        value=value,
        source=SourceRef(slide_number=5, shape_name="body", shape_id=1),
        extraction_method="test",
        confidence=confidence,
    )


def test_milestone_never_becomes_model_year() -> None:
    mapped = scope_candidates((_scope_field("milestone", "27.0M"),))
    assert mapped == ()
    overview = build_overview(mapped)
    assert overview["model_year"].canonical_value is None


def test_timing_token_never_becomes_model_year() -> None:
    mapped = scope_candidates((_scope_field("timing_token_unresolved", "28.5MY", FieldConfidence.LOW),))
    assert overview_has_model_year(mapped) is False


def overview_has_model_year(mapped) -> bool:
    return any(c.field_name == "model_year" for c in mapped)


def test_explicit_model_year_is_mapped_from_scope() -> None:
    mapped = scope_candidates((_scope_field("model_year", 2028),))
    overview = build_overview(mapped)
    assert overview["model_year"].canonical_value == 2028


# --- synthetic scope end to end ---------------------------------------------------------

def _scope_slide_with_both_displacements():
    from app.core.pptx.pptx_detailed_models import SlideElements, TextBlockInfo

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

    english = (
        "This material is the guideline for Bosch EMS components and the full-model development for below models "
        "which will be equipped with 1.2L DOHC 4-cylinder engine: 28MY 6SAA-MMC, engine and vehicle will be produced "
        "at a plant from Apr.2027. The contents herein shall be applied to the technical items of the consigned work "
        "and remain subject to the separate development contract for all terms and conditions."
    )
    japanese = "委託開発適用範囲 量産される28MY 6SAA-MMC (12L GDI 4気筒） に適用する Bosch EMS部品、及び Model 開発の指針である。 " * 2
    return SlideElements(
        slide_number=1,
        text_blocks=(block("2. Scope of Development Work", "title"), block(english, "en"), block(japanese, "jp")),
        tables=(),
    )


def test_scope_displacement_conflict_surfaces_in_overview_without_selection() -> None:
    result = build_scope((_scope_slide_with_both_displacements(),))
    overview = build_overview(scope_candidates(result.candidates))
    field = overview["displacement"]
    assert field.canonical is None
    assert {a.value for a in field.alternates} == {1.2, 12.0}


# --- sample-backed --------------------------------------------------------------------

requires_samples = pytest.mark.skipif(
    not SAMPLES.is_dir(), reason=f"sample folder not available at the configured path: {SAMPLES}"
)


@requires_samples
def test_6saammc_sample_overview_keeps_displacement_conflict_and_leaves_market_unresolved() -> None:
    path = SAMPLES / _SAMPLE_6SAAMMC
    if not path.exists():
        pytest.skip("6SAAMMC sample not present")
    with PptxHandler.open(path) as handler:
        slides = tuple(handler.get_slide_elements_detailed(n) for n in range(1, handler.slide_count() + 1))
    result = build_scope(slides)
    overview = build_overview(scope_candidates(result.candidates))
    assert overview["displacement"].canonical is None
    assert {a.value for a in overview["displacement"].alternates} == {1.2, 12.0}
    assert overview["market"].canonical_value is None
    assert overview["model_year"].canonical_value == 2028
