"""Target countries, EM/OBD/EVAPO regulations and Hardware: two-stage detection and two layouts.

Stage A: a short title-like shape with a regulation title alias, on a slide that also has a real table.
Stage B: header-level semantic evidence in the first rows and first column only; several signals are required.
Layouts: PIVOTED (variants across columns, field labels down rows) and ROW_ORIENTED (one entry per row).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.kom.models import SectionStatus
from app.core.pptx.pptx_detailed_models import DetailedTableInfo, SlideElements

_TITLE_ALIASES = (
    "targetcountriesemobdevaporegulationsandhardware",
    "targetcountries",
    "regulationsandhardware",
)
_MAX_TITLE_LENGTH = 90

_SIGNALS = {
    "regulation": r"\bregulations?\b",
    "hardware": r"\bhardware\b|\bhw\b",
    "country": r"\bcountr(?:y|ies)\b|\bmarkets?\b|\bdestination\b",
    "project": r"\bproject\b|\bvariant\b",
    "emission": r"\bemissions?\b",
    "obd": r"\bobd\b",
    "evapo": r"\bevapo?\b|\bevap\b",
}
# Sample-backed: 3 header signals separated the verified regulation tables from body-word false positives in
# 6WZX and 6SAAMMC. Not a universal guarantee; tune only with new evidence, never to force a section match.
REGULATION_SIGNAL_THRESHOLD = 3
# Signals count only from header rows 0 to HEADER_SCAN_ROWS - 1 and the first column; body values never count.
HEADER_SCAN_ROWS = 2


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("&", "and"))


@dataclass(frozen=True, slots=True)
class RegulationCandidate:
    slide_number: int
    table: DetailedTableInfo
    stage: str
    evidence: tuple[str, ...]
    title: str = ""


@dataclass(frozen=True, slots=True)
class RegulationDetection:
    """Candidates only. The section status is decided after parsing, never by detection alone."""

    candidates: tuple[RegulationCandidate, ...] = ()
    rejected: tuple[str, ...] = ()


def _header_text(table: DetailedTableInfo) -> str:
    cells = []
    for r in range(min(HEADER_SCAN_ROWS, table.rows)):
        for c in range(table.columns):
            cells.append(table.cell(r, c).normalized_text)
    for r in range(table.rows):
        cells.append(table.cell(r, 0).normalized_text)
    return " ".join(cells).lower()


def header_signals(table: DetailedTableInfo) -> tuple[str, ...]:
    """Which regulation-domain signals appear in the header rows or first column (not the body)."""
    blob = _header_text(table)
    return tuple(name for name, pattern in _SIGNALS.items() if re.search(pattern, blob))


def _title_match(elements: SlideElements) -> str | None:
    for block in elements.text_blocks:
        text = block.normalized_text
        if not text or len(text) > _MAX_TITLE_LENGTH:
            continue
        k = _key(text)
        if any(alias in k for alias in _TITLE_ALIASES):
            return text
    return None


def detect(slides: tuple[SlideElements, ...]) -> RegulationDetection:
    """Stage A (title) and Stage B (header semantics) across the whole deck; both run, results de-duplicated."""
    candidates: dict[tuple[int, str], RegulationCandidate] = {}
    rejected: list[str] = []
    for elements in slides:
        title = _title_match(elements)
        if title is not None and not elements.tables:
            rejected.append(f"s{elements.slide_number}: title without a table (contents or divider)")
        for table in elements.tables:
            signals = header_signals(table)
            key = (elements.slide_number, table.source.shape_name)
            if title is not None:
                candidates[key] = RegulationCandidate(elements.slide_number, table, "title", signals, title)
            elif len(signals) >= REGULATION_SIGNAL_THRESHOLD:
                candidates.setdefault(key, RegulationCandidate(elements.slide_number, table, "semantic", signals))
            elif signals:
                rejected.append(
                    f"s{elements.slide_number}: {len(signals)} signal(s); needs {REGULATION_SIGNAL_THRESHOLD}"
                )
    ordered = tuple(sorted(candidates.values(), key=lambda c: (c.slide_number, c.table.source.shape_name)))
    return RegulationDetection(ordered, tuple(rejected))
