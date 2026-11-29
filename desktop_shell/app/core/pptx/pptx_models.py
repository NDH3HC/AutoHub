"""Plain Python models returned by PptxHandler. They never hold python-pptx or COM objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class PptxEngineType(str, Enum):
    AUTO = "auto"
    PYTHON_PPTX = "python-pptx"
    COM = "com"


@dataclass(frozen=True, slots=True)
class SlideInfo:
    number: int
    title: str
    layout_name: str
    shape_count: int
    has_notes: bool
    hidden: bool


@dataclass(frozen=True, slots=True)
class ShapeInfo:
    name: str
    shape_type: str
    text: str
    left: int
    top: int
    width: int
    height: int
    placeholder_type: str | None = None


@dataclass(frozen=True, slots=True)
class TableInfo:
    slide_number: int
    shape_name: str
    rows: int
    columns: int
    values: tuple[tuple[str, ...], ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class PresentationInfo:
    path_name: str
    engine: PptxEngineType
    slide_count: int
    slide_width: int
    slide_height: int
    title: str
    author: str
    has_macros: bool
