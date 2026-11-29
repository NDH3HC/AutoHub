"""Qt-free result models for the PPTX Handler test suite. Results are structured; UI text is derived from them."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class PptxTestStatus(str, Enum):
    PASSED = "Passed"
    FAILED = "Failed"
    SKIPPED = "Skipped"
    CANCELLED = "Cancelled"


@dataclass(frozen=True, slots=True)
class SlideOption:
    """One slide as a structured value; `display_text` is derived, never parsed back."""

    slide_number: int
    title: str

    @property
    def display_text(self) -> str:
        return f"{self.slide_number} - {self.title or '(Untitled)'}"


@dataclass(frozen=True, slots=True)
class PptxTestResult:
    id: str
    name: str
    status: PptxTestStatus
    engine: str
    presentation_path: str
    duration_ms: int
    message: str = ""
    slide_number: int | None = None
    slide_title: str | None = None
    slide_count: int | None = None
    slides: tuple[SlideOption, ...] = ()
    text_preview: str | None = None
    text_truncated: bool = False
    output_paths: tuple[Path, ...] = ()
    error_details: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PptxRunSummary:
    status: PptxTestStatus
    engine: str
    presentation_name: str
    duration_ms: int
    passed: int
    failed: int
    skipped: int
    results: tuple[PptxTestResult, ...]
    slides: tuple[SlideOption, ...] = ()
    hidden_slide_export: str = ""
