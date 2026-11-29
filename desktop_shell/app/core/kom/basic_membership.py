"""Basic specification slide membership: INCLUDED, EXCLUDED, or AMBIGUOUS, each with evidence.

Section numbers are recorded as evidence only, never as the membership rule. A slide is INCLUDED only with
structural proof (the Basic title and normalizable specification content). A title carried by a slide with no
specification content, or whose section number disagrees with the dominant one and has no other proof, is
AMBIGUOUS. Timing and schedule slides are EXCLUDED.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum

from app.core.kom.basic_section import SlideEvidence
from app.core.kom.table_classifier import classify_table
from app.core.kom.models import BlockType


class Membership(str, Enum):
    INCLUDED = "INCLUDED"
    EXCLUDED = "EXCLUDED"
    AMBIGUOUS = "AMBIGUOUS"


@dataclass(frozen=True, slots=True)
class MembershipDecision:
    slide_number: int
    decision: Membership
    confidence: str
    evidence: tuple[str, ...]


_EXCLUDE_LAYOUTS = frozenset({"timing-strip", "timing-grid", "schedule-axis"})
_SPEC_BLOCKS = frozenset({BlockType.VARIANT_MATRIX, BlockType.LABEL_VALUE, BlockType.ROW_TABLE})


def _spec_tables(evidence: SlideEvidence) -> tuple[int, int]:
    """(normalizable specification tables, schedule-like tables) on the slide."""
    spec = 0
    schedule = 0
    for table in evidence.elements.tables:
        shape = classify_table(table)
        if shape.layout_type in _EXCLUDE_LAYOUTS:
            schedule += 1
        elif shape.block_type in _SPEC_BLOCKS:
            spec += 1
    return spec, schedule


def decide_membership(evidence: tuple[SlideEvidence, ...]) -> tuple[MembershipDecision, ...]:
    """Decide membership for every slide that carries a Basic signal (title, section number, or table)."""
    titled_numbers = [n for item in evidence if item.has_title for n in item.section_numbers]
    dominant = Counter(titled_numbers).most_common(1)[0][0] if titled_numbers else None
    decisions: list[MembershipDecision] = []
    for item in evidence:
        spec, schedule = _spec_tables(item)
        notes: list[str] = []
        if item.has_title:
            notes.append("basic title present")
        if item.section_numbers:
            notes.append(f"section numbers {','.join(item.section_numbers)}")
        if schedule:
            notes.append(f"{schedule} schedule/timing table(s) excluded")
        if spec:
            notes.append(f"{spec} normalizable specification table(s)")

        if not item.has_title and spec == 0:
            continue
        if schedule and spec == 0:
            decisions.append(MembershipDecision(item.slide_number, Membership.EXCLUDED, "high", tuple(notes)))
            continue
        if not item.has_title and spec > 0:
            # Untitled specification content needs a number that matches the Basic section to stay plausible.
            matches_dominant = dominant is not None and dominant in item.section_numbers
            if matches_dominant:
                notes.append("no Basic title; section number matches dominant, membership unproven")
                decisions.append(MembershipDecision(item.slide_number, Membership.AMBIGUOUS, "low", tuple(notes)))
            else:
                notes.append("no Basic title and no matching section number; no Basic evidence")
                decisions.append(MembershipDecision(item.slide_number, Membership.EXCLUDED, "medium", tuple(notes)))
            continue
        if item.has_title and spec > 0:
            conflicts = bool(dominant is not None and item.section_numbers and dominant not in item.section_numbers)
            if conflicts:
                notes.append(f"section number differs from dominant {dominant}; content still proves membership")
            decisions.append(MembershipDecision(item.slide_number, Membership.INCLUDED, "high" if not conflicts else "medium", tuple(notes)))
            continue
        if item.has_title and spec == 0:
            notes.append("title with no specification content; likely divider or title-only slide")
            decisions.append(MembershipDecision(item.slide_number, Membership.AMBIGUOUS, "low", tuple(notes)))
            continue
    return tuple(decisions)
