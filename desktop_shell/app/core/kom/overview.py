"""Canonical Overview fields from all reliable candidates: priority, alternates, provenance, conflicts, and reasons.

Priority is fixed: explicit Scope, high-confidence Scope, Basic specification, Regulations and Hardware, other reliable
sections, then filename. A value from a lower tier never overrides a higher tier. Candidates at the same tier that
disagree are a VALUE_CONFLICT, and no canonical value is selected for them. Unknown values stay None.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.core.kom.models import FieldConfidence, KoMFieldCandidate


class Tier(int, Enum):
    SCOPE_EXPLICIT = 1
    SCOPE_SEMANTIC = 2
    BASIC = 3
    REGULATIONS = 4
    OTHER = 5
    FILENAME = 6


@dataclass(frozen=True, slots=True)
class OverviewCandidate:
    field_name: str
    display: str
    value: str | int | float | None
    tier: Tier
    source_slide: int | None
    source_label: str
    confidence: FieldConfidence


@dataclass(frozen=True, slots=True)
class OverviewField:
    field_name: str
    canonical: str | None
    canonical_value: str | int | float | None
    selection_reason: str
    alternates: tuple[OverviewCandidate, ...] = ()
    conflicts: tuple[str, ...] = ()
    source_slides: tuple[int, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)


_OVERVIEW_FIELDS = ("project", "model_year", "market", "displacement", "cylinders", "variants")
_SCOPE_FIELD_TO_OVERVIEW = {
    "project_name": "project",
    "model_year": "model_year",
    "displacement": "displacement",
    "cylinder_count": "cylinders",
}


def scope_candidates(scope_fields: tuple[KoMFieldCandidate, ...]) -> tuple[OverviewCandidate, ...]:
    """Map verified Scope candidates to Overview fields. Milestones and timing tokens never become model years."""
    out: list[OverviewCandidate] = []
    for c in scope_fields:
        target = _SCOPE_FIELD_TO_OVERVIEW.get(c.field_name)
        if target is None:
            continue
        tier = Tier.SCOPE_EXPLICIT if c.confidence is FieldConfidence.EXPLICIT else Tier.SCOPE_SEMANTIC
        out.append(
            OverviewCandidate(
                field_name=target,
                display=c.display,
                value=c.value,
                tier=tier,
                source_slide=c.source.slide_number if c.source else None,
                source_label="Scope of Development Work",
                confidence=c.confidence,
            )
        )
    return tuple(out)


def _pick(field_name: str, candidates: tuple[OverviewCandidate, ...]) -> OverviewField:
    relevant = [c for c in candidates if c.field_name == field_name and c.value is not None]
    if not relevant:
        return OverviewField(
            field_name=field_name,
            canonical=None,
            canonical_value=None,
            selection_reason="no reliable candidate; left unresolved",
        )

    best_tier = min(c.tier for c in relevant)
    top = [c for c in relevant if c.tier is best_tier]
    # Partition by position, not equality: two identical-looking candidates from different sources must both survive.
    lower = [c for c in relevant if c.tier is not best_tier]
    distinct = {str(c.value) for c in top}
    slides = tuple(sorted({c.source_slide for c in relevant if c.source_slide is not None}))

    if len(distinct) > 1:
        return OverviewField(
            field_name=field_name,
            canonical=None,
            canonical_value=None,
            selection_reason=(
                f"VALUE_CONFLICT at tier {best_tier.name}: no documented rule selects one; all candidates kept"
            ),
            alternates=tuple(top) + tuple(lower),
            conflicts=(f"{field_name}: {len(distinct)} differing values at tier {best_tier.name}",),
            source_slides=slides,
        )

    chosen = top[0]
    lower_conflicts = tuple(
        f"{field_name}: {c.source_label} at tier {c.tier.name} differs from the selected value"
        for c in lower
        if str(c.value) != str(chosen.value)
    )
    return OverviewField(
        field_name=field_name,
        canonical=chosen.display,
        canonical_value=chosen.value,
        selection_reason=f"selected from tier {best_tier.name}: {chosen.source_label}",
        alternates=tuple(top[1:]) + tuple(lower),
        conflicts=lower_conflicts,
        source_slides=slides,
    )


def build_overview(candidates: tuple[OverviewCandidate, ...]) -> dict[str, OverviewField]:
    """One OverviewField per Overview field. Market and variants are only filled by reliable candidates."""
    return {name: _pick(name, candidates) for name in _OVERVIEW_FIELDS}
