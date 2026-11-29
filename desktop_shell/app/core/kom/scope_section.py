"""Scope of Development Work section: candidates from the verified Scope parser, with a typed VALUE_CONFLICT record.

Displacement candidates are kept as found, including both the English 1.2 L and the Japanese 12 L from one source. Neither
is corrected or selected: no documented priority rule chooses between them. Market is never inferred from scope text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.kom.models import KoMFieldCandidate, SectionStatus
from app.core.kom.scope_parser import parse_scope_text
from app.core.pptx.pptx_detailed_models import SlideElements

_SCOPE_TITLE_KEY = "scopeofdevelopmentwork"
_MIN_BODY_LENGTH = 200
_MAX_TITLE_LENGTH = 60
_CORE_FIELDS = ("project_name", "displacement", "cylinder_count")
_EXPECTED_FIELDS = ("project_name", "model_year", "displacement", "cylinder_count", "market")


@dataclass(frozen=True, slots=True)
class ConflictRecord:
    field_name: str
    conflict_type: str
    candidates: tuple[KoMFieldCandidate, ...]
    selected: KoMFieldCandidate | None
    selection_reason: str


@dataclass(frozen=True, slots=True)
class ScopeResult:
    status: SectionStatus
    candidates: tuple[KoMFieldCandidate, ...] = ()
    unresolved: tuple[str, ...] = ()
    conflicts: tuple[ConflictRecord, ...] = ()
    source_slides: tuple[int, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _is_scope_title(text: str) -> bool:
    """A short block carrying the Scope title. A long block that lists several section titles is a contents slide."""
    return len(text) <= _MAX_TITLE_LENGTH and _SCOPE_TITLE_KEY in _key(text)


def _is_data_slide(elements: SlideElements) -> bool:
    titled = any(_is_scope_title(b.normalized_text) for b in elements.text_blocks)
    has_body = any(len(b.normalized_text) >= _MIN_BODY_LENGTH for b in elements.text_blocks)
    return titled and has_body


def _displacement_conflict(candidates: list[KoMFieldCandidate]) -> list[ConflictRecord]:
    """Differing displacement values are a VALUE_CONFLICT. No documented priority rule selects one, so none is chosen."""
    displacements = [c for c in candidates if c.field_name == "displacement"]
    values = {float(c.value) for c in displacements if c.value is not None}
    if len(values) <= 1:
        return []
    return [
        ConflictRecord(
            field_name="displacement",
            conflict_type="VALUE_CONFLICT",
            candidates=tuple(displacements),
            selected=None,
            selection_reason=(
                "candidates differ and no documented priority rule selects one; all candidates kept with their source"
            ),
        )
    ]


def build_scope(slides: tuple[SlideElements, ...]) -> ScopeResult:
    data_slides = tuple(e for e in slides if _is_data_slide(e))
    if not data_slides:
        return ScopeResult(status=SectionStatus.NOT_FOUND)

    candidates: list[KoMFieldCandidate] = []
    for elements in data_slides:
        for block in elements.text_blocks:
            fields, _notes = parse_scope_text(block.normalized_text, block.source)
            candidates.extend(fields)

    names = {c.field_name for c in candidates}
    unresolved = tuple(name for name in _EXPECTED_FIELDS if name not in names)
    conflicts = _displacement_conflict(candidates)

    warnings: list[str] = []
    if conflicts:
        warnings.append("displacement candidates conflict; both kept, no canonical value selected")
    if "market" in unresolved:
        warnings.append("market not stated in scope text; left unresolved")

    core_resolved = all(name in names for name in _CORE_FIELDS)
    status = (
        SectionStatus.PARTIALLY_PARSED
        if (unresolved or conflicts or not core_resolved)
        else SectionStatus.PARSED
    )
    return ScopeResult(
        status=status,
        candidates=tuple(candidates),
        unresolved=unresolved,
        conflicts=tuple(conflicts),
        source_slides=tuple(sorted({e.slide_number for e in data_slides})),
        warnings=tuple(warnings),
    )
