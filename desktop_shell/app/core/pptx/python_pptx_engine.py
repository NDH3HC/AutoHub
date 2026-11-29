"""python-pptx engine: the only module that touches python-pptx objects. Everything it returns is a plain model.

Slide numbers are one-based at this boundary and translated to zero-based collection indexes internally.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.exc import PackageNotFoundError
from pptx.util import Emu

from app.core.pptx.pptx_errors import (
    PresentationCorruptedError,
    PresentationNotFoundError,
    PptxHandlerError,
    PptxSaveError,
    ShapeNotFoundError,
    SlideNotFoundError,
)
from app.core.pptx.pptx_detailed_models import SlideElements
from app.core.pptx.pptx_detailed_reader import read_slide_elements
from app.core.pptx.pptx_logging import logger, safe_file_name
from app.core.pptx.pptx_models import PptxEngineType, PresentationInfo, ShapeInfo, SlideInfo, TableInfo


_SHAPE_TYPE_NAMES = {
    1: "AUTO_SHAPE",
    3: "CHART",
    6: "GROUP",
    13: "PICTURE",
    14: "PLACEHOLDER",
    17: "TEXT_BOX",
    19: "TABLE",
}


class PythonPptxEngine:
    """One presentation session. Owned by a single caller; never shared across threads."""

    engine_type = PptxEngineType.PYTHON_PPTX

    def __init__(self, path: Path) -> None:
        self._path = path
        self._presentation: Any = None

    # --- lifecycle ----------------------------------------------------------------

    def open(self) -> None:
        if not self._path.exists():
            raise PresentationNotFoundError("Presentation file was not found.", operation="open", path=self._path)
        try:
            self._presentation = Presentation(str(self._path))
        except PackageNotFoundError as error:
            raise PresentationCorruptedError(
                "The presentation could not be read. It may be damaged or not a PowerPoint file.",
                operation="open",
                path=self._path,
            ) from error
        except (zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
            raise PresentationCorruptedError(
                "The presentation could not be read. It may be damaged or not a PowerPoint file.",
                operation="open",
                path=self._path,
            ) from error
        logger.info("pptx.opened engine=python-pptx file=%s", safe_file_name(self._path))

    def close(self) -> None:
        self._presentation = None

    # --- metadata and slides -----------------------------------------------------------

    def info(self) -> PresentationInfo:
        self._require_open("info")
        props = self._presentation.core_properties
        return PresentationInfo(
            path_name=str(self._path),
            engine=PptxEngineType.PYTHON_PPTX,
            slide_count=self.slide_count(),
            slide_width=int(self._presentation.slide_width or 0),
            slide_height=int(self._presentation.slide_height or 0),
            title=str(props.title or ""),
            author=str(props.author or ""),
            has_macros=self._path.suffix.lower() == ".pptm",
        )

    def slide_count(self) -> int:
        self._require_open("slide_count")
        return len(self._presentation.slides)

    def list_slides(self) -> tuple[SlideInfo, ...]:
        self._require_open("list_slides")
        return tuple(self.get_slide_info(number) for number in range(1, self.slide_count() + 1))

    def get_slide_info(self, number: int) -> SlideInfo:
        slide = self._slide(number)
        return SlideInfo(
            number=number,
            title=self._title_text(slide),
            layout_name=str(slide.slide_layout.name),
            shape_count=len(slide.shapes),
            has_notes=bool(slide.has_notes_slide),
            hidden=slide._element.get("show") == "0",
        )

    def get_slide_title(self, number: int) -> str:
        return self._title_text(self._slide(number))

    def get_slide_text(self, number: int) -> str:
        slide = self._slide(number)
        parts = [shape.text_frame.text for shape in slide.shapes if shape.has_text_frame]
        return "\n".join(part for part in parts if part)

    def get_shapes(self, number: int) -> tuple[ShapeInfo, ...]:
        slide = self._slide(number)
        return tuple(_shape_info(shape) for shape in slide.shapes)

    def get_tables(self, number: int) -> tuple[TableInfo, ...]:
        slide = self._slide(number)
        tables: list[TableInfo] = []
        for shape in slide.shapes:
            if not shape.has_table:
                continue
            grid = tuple(
                tuple(cell.text for cell in row.cells) for row in shape.table.rows
            )
            tables.append(
                TableInfo(
                    slide_number=number,
                    shape_name=str(shape.name),
                    rows=len(grid),
                    columns=len(grid[0]) if grid else 0,
                    values=grid,
                )
            )
        return tuple(tables)

    def get_notes(self, number: int) -> str:
        slide = self._slide(number)
        if not slide.has_notes_slide:
            return ""
        return slide.notes_slide.notes_text_frame.text or ""

    def get_slide_elements_detailed(self, number: int) -> SlideElements:
        return read_slide_elements(number, self._slide(number))

    # --- search and replace ------------------------------------------------------------

    def find_text(self, needle: str) -> tuple[tuple[int, str], ...]:
        """Return (slide_number, shape_name) for each shape whose text contains the needle."""
        self._require_open("find_text")
        if not needle:
            raise PptxHandlerError("Search text cannot be empty.", operation="find_text", path=self._path)
        hits: list[tuple[int, str]] = []
        for number in range(1, self.slide_count() + 1):
            for shape in self._slide(number).shapes:
                if shape.has_text_frame and needle in shape.text_frame.text:
                    hits.append((number, str(shape.name)))
        return tuple(hits)

    def replace_text(self, needle: str, replacement: str) -> int:
        """Replace text inside existing runs so formatting is kept. Returns the number of replacements.

        A match that spans several runs is replaced in the first run it starts in, so the run boundaries and
        their formatting are not rebuilt; this is a documented limitation.
        """
        self._require_open("replace_text")
        if not needle:
            raise PptxHandlerError("Search text cannot be empty.", operation="replace_text", path=self._path)
        count = 0
        for number in range(1, self.slide_count() + 1):
            for shape in self._slide(number).shapes:
                if not shape.has_text_frame:
                    continue
                for paragraph in shape.text_frame.paragraphs:
                    for run in paragraph.runs:
                        if needle in run.text:
                            count += run.text.count(needle)
                            run.text = run.text.replace(needle, replacement)
        return count

    def replace_placeholder(self, number: int, placeholder_name: str, text: str) -> None:
        """Replace a placeholder's whole text. Run formatting inside that placeholder is not preserved."""
        slide = self._slide(number)
        for shape in slide.placeholders:
            if shape.name == placeholder_name:
                shape.text_frame.text = text
                return
        raise ShapeNotFoundError(
            "Placeholder was not found on this slide.",
            operation="replace_placeholder",
            path=self._path,
            slide=number,
            shape=placeholder_name,
        )

    # --- slide structure ----------------------------------------------------------------

    def add_slide(self, layout_index: int = 1) -> int:
        self._require_open("add_slide")
        layouts = self._presentation.slide_layouts
        if not 0 <= layout_index < len(layouts):
            raise PptxHandlerError("Slide layout was not found.", operation="add_slide", path=self._path)
        self._presentation.slides.add_slide(layouts[layout_index])
        return self.slide_count()

    def remove_slide(self, number: int) -> None:
        self._require_open("remove_slide")
        slides = self._presentation.slides
        index = self._index(number)
        slide_id = slides._sldIdLst[index]
        self._presentation.part.drop_rel(slide_id.rId)
        del slides._sldIdLst[index]

    def reorder_slide(self, number: int, new_number: int) -> None:
        self._require_open("reorder_slide")
        slides = self._presentation.slides
        count = len(slides)
        if not 1 <= new_number <= count:
            raise SlideNotFoundError("Target slide position is outside the presentation.", operation="reorder_slide")
        source = self._index(number)
        target = new_number - 1
        element = slides._sldIdLst[source]
        slides._sldIdLst.remove(element)
        slides._sldIdLst.insert(target, element)

    # --- save ---------------------------------------------------------------------------

    def save(self, destination: Path) -> None:
        self._require_open("save")
        try:
            self._presentation.save(str(destination))
        except OSError as error:
            raise PptxSaveError("The presentation could not be saved.", operation="save", path=destination) from error

    # --- helpers ------------------------------------------------------------------------

    def _require_open(self, operation: str) -> None:
        if self._presentation is None:
            raise PptxHandlerError("Presentation is not open.", operation=operation, path=self._path)

    def _index(self, number: int) -> int:
        count = self.slide_count()
        if not 1 <= number <= count:
            raise SlideNotFoundError(
                "Slide number is outside the presentation.",
                operation="access",
                path=self._path,
                slide=number,
            )
        return number - 1

    def _slide(self, number: int) -> Any:
        self._require_open("access")
        return self._presentation.slides[self._index(number)]

    @staticmethod
    def _title_text(slide: Any) -> str:
        title = slide.shapes.title
        return str(title.text_frame.text) if title is not None and title.has_text_frame else ""


def _placeholder_name(placeholder_type: Any) -> str:
    return str(getattr(placeholder_type, "name", "") or "OTHER")


def _shape_info(shape: Any) -> ShapeInfo:
    shape_type = _SHAPE_TYPE_NAMES.get(int(shape.shape_type) if shape.shape_type is not None else 0, "OTHER")
    placeholder = None
    if shape.is_placeholder:
        placeholder = _placeholder_name(shape.placeholder_format.type)
    text = shape.text_frame.text if shape.has_text_frame else ""
    return ShapeInfo(
        name=str(shape.name),
        shape_type=shape_type,
        text=text,
        left=int(Emu(shape.left or 0)),
        top=int(Emu(shape.top or 0)),
        width=int(Emu(shape.width or 0)),
        height=int(Emu(shape.height or 0)),
        placeholder_type=placeholder,
    )
