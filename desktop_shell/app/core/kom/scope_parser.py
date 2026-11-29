"""Scope of Development Work: extract explicit fields from free text. Pure functions; no PowerPoint objects.

Each field is taken only from an explicit token. Unresolved fields stay unresolved; nothing is inferred from position.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.kom.models import FieldConfidence, KoMFieldCandidate
from app.core.pptx.pptx_detailed_models import SourceRef

_MY_BEFORE = re.compile(r"(?<![A-Za-z0-9.])(\d{2}|\d{4})\s?MY(?![A-Za-z])", re.IGNORECASE)
_MY_AFTER = re.compile(r"(?<![A-Za-z0-9])MY\s?(\d{2}|\d{4})(?![0-9])", re.IGNORECASE)
_DISPLACEMENT_L = re.compile(
    r"(?<![A-Za-z0-9.])(\d+\.\d{1,2}|\d{1,2})\s?L(?=\s+(?:GDI|DOHC|engine|PFI|TGDI|MPI|HEV|\)|）))",
    re.IGNORECASE,
)
_MILESTONE = re.compile(r"(?<![A-Za-z0-9.])(\d{2}\.\d{1,2}[A-Z]{0,3})(?=\s)")
_DECIMAL_MY = re.compile(r"(?<![A-Za-z0-9.])(\d{2}\.\d{1,2})\s?MY(?![A-Za-z])", re.IGNORECASE)
_DISPLACEMENT_CC = re.compile(r"(?<![A-Za-z0-9])(\d{3,4})\s?cc(?![A-Za-z])", re.IGNORECASE)
_CYLINDERS_EN = re.compile(r"(?<![A-Za-z0-9])(\d{1,2})\s?-?\s?(?:cylinder|cyl)(?![A-Za-z])", re.IGNORECASE)
_CYLINDERS_JA = re.compile(r"(\d{1,2})\s?気筒")
_CYLINDERS_IN = re.compile(r"(?<![A-Za-z0-9])I(\d{1,2})(?![0-9])")
_LEAD_IN = re.compile(r"(?:engine|engines)\s*[:：]\s*", re.IGNORECASE)
_MILESTONE_PREFIX = re.compile(r"^\s*\d{2}\.\d{1,2}[A-Z]{0,3}(?=\s)")
_PROJECT_TOKEN = re.compile(r"^([0-9]{1,2}[A-Z0-9]{1,4}(?:-[A-Z0-9]{1,6})?)(?=[\s,.;:()（）]|$)")


@dataclass(frozen=True, slots=True)
class _Found:
    display: str
    value: str | int | float
    start: int


def _field(
    name: str,
    found: _Found,
    source: SourceRef | None,
    method: str,
    confidence: FieldConfidence,
    warnings: tuple[str, ...] = (),
) -> KoMFieldCandidate:
    return KoMFieldCandidate(
        field_name=name,
        display=found.display,
        value=found.value,
        source=source,
        extraction_method=method,
        confidence=confidence,
        warnings=warnings,
    )


def _model_year(text: str) -> list[_Found]:
    """Explicit MY forms only: NNMY, NNNNMY, MYNN, MYNNNN. A bare year is not accepted without MY."""
    found: list[_Found] = []
    for pattern in (_MY_BEFORE, _MY_AFTER):
        for match in pattern.finditer(text):
            digits = match.group(1)
            year = int(digits) if len(digits) == 4 else 2000 + int(digits)
            found.append(_Found(display=match.group(0).strip(), value=year, start=match.start()))
    return found


def _displacement(text: str) -> list[_Found]:
    """Explicit units only. Liters and cc are normalized from their own unit; nothing is converted implicitly."""
    found: list[_Found] = []
    for match in _DISPLACEMENT_L.finditer(text):
        found.append(_Found(display=match.group(0).strip(), value=float(match.group(1)), start=match.start()))
    for match in _DISPLACEMENT_CC.finditer(text):
        found.append(_Found(display=match.group(0).strip(), value=int(match.group(1)), start=match.start()))
    return found


def _cylinders(text: str) -> list[_Found]:
    found: list[_Found] = []
    for pattern in (_CYLINDERS_EN, _CYLINDERS_JA, _CYLINDERS_IN):
        for match in pattern.finditer(text):
            found.append(_Found(display=match.group(0).strip(), value=int(match.group(1)), start=match.start()))
    return found


def _project_candidate(text: str) -> _Found | None:
    """The project code after the 'engine:' lead-in, skipping one leading MY or milestone token."""
    lead = _LEAD_IN.search(text)
    if lead is None:
        return None
    tail = text[lead.end():]
    tail = _MY_BEFORE.sub("", tail, count=1)
    tail = _MILESTONE_PREFIX.sub("", tail, count=1).lstrip(" ,")
    match = _PROJECT_TOKEN.match(tail)
    if match is None:
        return None
    token = match.group(1)
    if token.isdigit() or not any(ch.isalpha() for ch in token):
        return None
    return _Found(display=token, value=token, start=lead.end())


def _milestones(text: str) -> list[_Found]:
    """Timing milestone such as 27.0M. Kept as its own field; never converted to a model year."""
    decimal_my = {m.start() for m in _DECIMAL_MY.finditer(text)}
    return [
        _Found(display=m.group(1), value=m.group(1), start=m.start())
        for m in _MILESTONE.finditer(text)
        if m.start() not in decimal_my
    ]


def _ambiguous_timing(text: str) -> list[_Found]:
    """Decimal NN.NMY tokens: neither a model year nor a milestone can be proven, so the raw token is kept."""
    return [_Found(display=m.group(0).strip(), value=m.group(1), start=m.start()) for m in _DECIMAL_MY.finditer(text)]


def _displacement_liters(found: _Found) -> float:
    return float(found.value)


def parse_scope_text(text: str, source: SourceRef | None) -> tuple[list[KoMFieldCandidate], list[str]]:
    """Return field candidates and warning codes. Multiple candidates for one field are all kept."""
    fields: list[KoMFieldCandidate] = []
    notes: list[str] = []

    for found in _model_year(text):
        fields.append(_field("model_year", found, source, "explicit MY token", FieldConfidence.EXPLICIT))

    for found in _milestones(text):
        fields.append(_field("milestone", found, source, "timing milestone token", FieldConfidence.EXPLICIT))

    for found in _ambiguous_timing(text):
        fields.append(
            _field(
                "timing_token_unresolved",
                found,
                source,
                "decimal token with MY suffix; meaning not established",
                FieldConfidence.LOW,
                ("kept raw; not classified as model year or milestone",),
            )
        )

    for found in _displacement(text):
        fields.append(_field("displacement", found, source, "explicit unit token", FieldConfidence.EXPLICIT))

    for found in _cylinders(text):
        fields.append(_field("cylinder_count", found, source, "explicit cylinder token", FieldConfidence.EXPLICIT))

    project = _project_candidate(text)
    if project is not None:
        fields.append(
            _field(
                "project_name",
                project,
                source,
                "project token after engine lead-in",
                FieldConfidence.HIGH,
                ("inferred from scope text; no explicit label",),
            )
        )
    else:
        notes.append("project_name_not_found")

    return fields, notes
