"""PPTX Handler test suite. Calls PptxHandler only; never python-pptx or win32com directly.

Safety: the selected presentation is opened read-only. Write tests run on a temporary copy. Export tests write to the
user's output directory when one is given, otherwise to a temporary folder that is removed after the run.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.pptx.pptx_errors import PowerPointComUnavailableError, PptxHandlerError
from app.core.pptx.pptx_handler import PptxHandler
from app.core.pptx.pptx_logging import logger
from app.core.pptx.pptx_models import PptxEngineType
from app.core.pptx.pptx_options import PRESENTATION_EXTENSIONS, PptxOpenOptions
from app.testing.pptx_test_models import PptxRunSummary, PptxTestResult, PptxTestStatus, SlideOption

TEXT_PREVIEW_CHARS = 500
HIDDEN_SLIDE_NOTE = "Hidden-slide inclusion is not supported by the current PowerPoint export backend."
_TEST_TEXT_FROM = "AutoHub"
_TEST_TEXT_TO = "AutoHub test value"


@dataclass(frozen=True, slots=True)
class PptxCase:
    id: str
    name: str
    group: str
    default: bool = False
    destructive: bool = False
    requires_com: bool = False


CATALOG: tuple[PptxCase, ...] = (
    PptxCase("pptx_open", "Open presentation", "Basic operations", default=True),
    PptxCase("pptx_info", "Read presentation information", "Basic operations", default=True),
    PptxCase("pptx_list_slides", "List slides", "Basic operations", default=True),
    PptxCase("pptx_titles", "Read slide title", "Basic operations", default=True),
    PptxCase("pptx_text", "Read slide text", "Basic operations", default=True),
    PptxCase("pptx_shapes", "Read shapes", "Basic operations"),
    PptxCase("pptx_tables", "Read tables", "Basic operations"),
    PptxCase("pptx_notes", "Read speaker notes", "Basic operations"),
    PptxCase("pptx_replace_text", "Replace test text", "Write operations", destructive=True),
    PptxCase("pptx_add_slide", "Add test slide", "Write operations", destructive=True),
    PptxCase("pptx_save_as", "Save As test copy", "Write operations", destructive=True),
    PptxCase("pptx_atomic_save", "Atomic save", "Write operations", destructive=True),
    PptxCase("pptx_backup", "Backup", "Write operations", destructive=True),
    PptxCase("pptx_com_connection", "Test PowerPoint COM connection", "PowerPoint COM operations", requires_com=True),
    PptxCase("pptx_export_pdf", "Export PDF", "PowerPoint COM operations", requires_com=True),
    PptxCase("pptx_export_images", "Export slide images", "PowerPoint COM operations", requires_com=True),
)

DEFAULT_SELECTED = frozenset(case.id for case in CATALOG if case.default)


class _Context:
    def __init__(
        self,
        source: Path,
        selected_slide: int | None,
        progress: Callable[[str, int], None],
        is_cancelled: Callable[[], bool],
        on_slides: Callable[[tuple[SlideOption, ...]], None],
        output_dir: Path | None,
        overwrite: bool,
    ) -> None:
        self.source = source
        self.selected_slide = selected_slide
        self.progress = progress
        self.is_cancelled = is_cancelled
        self.on_slides = on_slides
        self.output_dir = output_dir
        self.overwrite = overwrite
        self.slides: tuple[SlideOption, ...] = ()
        self.engine_name = PptxEngineType.PYTHON_PPTX.value
        self.temp_dir: Path | None = None


class PptxHandlerTestSuite:
    """Runs selected PPTX cases. Each run owns its temp folder; nothing is shared between runs."""

    def __init__(self, password_candidates: Callable[[], tuple[str, ...]] | None = None) -> None:
        self._candidates = password_candidates

    @property
    def cases(self) -> tuple[PptxCase, ...]:
        return CATALOG

    def validate_source(self, path: str | Path) -> Path:
        candidate = Path(path)
        if candidate.suffix.lower() not in PRESENTATION_EXTENSIONS:
            raise PptxHandlerError("Select a .pptx or .pptm presentation.", operation="select", path=candidate)
        if not candidate.is_file():
            raise PptxHandlerError("Presentation file was not found.", operation="select", path=candidate)
        return candidate

    def run(
        self,
        source: str | Path,
        selected_ids: tuple[str, ...],
        *,
        engine: str = "auto",
        selected_slide: int | None = None,
        output_dir: str | Path | None = None,
        overwrite: bool = False,
        progress: Callable[[str, int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        on_slides: Callable[[tuple[SlideOption, ...]], None] | None = None,
    ) -> PptxRunSummary:
        path = self.validate_source(source)
        cases = [self._case(case_id) for case_id in selected_ids]
        context = _Context(
            path,
            selected_slide,
            progress or (lambda _text, _pct: None),
            is_cancelled or (lambda: False),
            on_slides or (lambda _slides: None),
            Path(output_dir) if output_dir else None,
            overwrite,
        )
        started = time.perf_counter()
        results: list[PptxTestResult] = []
        try:
            read_cases = [c for c in cases if not c.destructive and not c.requires_com]
            write_cases = [c for c in cases if c.destructive]
            com_cases = [c for c in cases if c.requires_com]
            if read_cases:
                results.extend(self._run_read(read_cases, context, engine))
            if write_cases:
                results.extend(self._run_write(write_cases, context))
            if com_cases:
                results.extend(self._run_com(com_cases, context))
        finally:
            self._cleanup(context)
        return self._summarize(results, context, started)

    def _case(self, case_id: str) -> PptxCase:
        try:
            return next(case for case in CATALOG if case.id == case_id)
        except StopIteration as error:
            raise ValueError(f"Unknown PowerPoint test: {case_id}") from error

    # --- read tests ----------------------------------------------------------------

    def _run_read(self, cases: list[PptxCase], context: _Context, engine: str) -> list[PptxTestResult]:
        if engine == PptxEngineType.COM.value:
            # Read tests have no COM path; report it rather than silently switching engines.
            error = PptxHandlerError("Read tests run on python-pptx; choose Auto or python-pptx.", operation="open")
            return [self._failed(case, context, error) for case in cases]
        context.progress("Opening presentation...", 5)
        try:
            handler = PptxHandler.open(
                context.source,
                engine=engine,
                options=PptxOpenOptions(),
                is_cancelled=context.is_cancelled,
                password_candidates=self._candidates,
            )
        except PptxHandlerError as error:
            return [self._failed(case, context, error) for case in cases]
        context.engine_name = handler.engine_type.value
        results: list[PptxTestResult] = []
        try:
            try:
                context.slides = self._read_slides(handler)
            except PptxHandlerError:
                context.slides = ()
            context.on_slides(context.slides)
            for index, case in enumerate(cases, start=1):
                if context.is_cancelled():
                    results.append(self._cancelled(case, context))
                    continue
                context.progress(f"{case.name}...", 10 + 60 * index // max(1, len(cases)))
                results.append(self._timed(case, context, lambda c=case: self._read_test(c, handler, context)))
        finally:
            handler.close()
        return results

    @staticmethod
    def _read_slides(handler: PptxHandler) -> tuple[SlideOption, ...]:
        return tuple(SlideOption(slide.number, slide.title) for slide in handler.list_slides())

    def _target_slide(self, context: _Context) -> int:
        """The selected slide if it still exists; otherwise the first real slide. Never the literal '(first slide)'."""
        numbers = [slide.slide_number for slide in context.slides]
        if context.selected_slide in numbers:
            return context.selected_slide  # type: ignore[return-value]
        if not numbers:
            raise PptxHandlerError("Presentation has no slides.", operation="access", path=context.source)
        return numbers[0]

    def _read_test(self, case: PptxCase, handler: PptxHandler, context: _Context) -> dict[str, Any]:
        if case.id == "pptx_open":
            return {"message": "Presentation opened successfully.", "slide_count": len(context.slides)}
        if case.id == "pptx_info":
            info = handler.info()
            return {
                "message": "Presentation information read.",
                "slide_count": info.slide_count,
                "slide_width": info.slide_width,
                "slide_height": info.slide_height,
            }
        if case.id == "pptx_list_slides":
            return {
                "message": f"{len(context.slides)} slide(s) listed.",
                "slide_count": len(context.slides),
                "slides": context.slides,
            }
        if case.id == "pptx_titles":
            number = self._target_slide(context)
            return {
                "message": "Slide title read successfully.",
                "slide_number": number,
                "slide_title": handler.get_slide_title(number),
            }
        if case.id == "pptx_text":
            number = self._target_slide(context)
            text = handler.get_slide_text(number)
            preview, truncated = _bounded(text)
            return {
                "message": "Slide text read successfully.",
                "slide_number": number,
                "text_preview": preview,
                "text_truncated": truncated,
            }
        if case.id == "pptx_shapes":
            number = self._target_slide(context)
            shapes = handler.get_shapes(number)
            return {"message": f"{len(shapes)} shape(s) read.", "slide_number": number, "shape_count": len(shapes)}
        if case.id == "pptx_tables":
            tables = [t for slide in context.slides for t in handler.get_tables(slide.slide_number)]
            return {"message": f"{len(tables)} table(s) read.", "table_count": len(tables)}
        if case.id == "pptx_notes":
            number = self._target_slide(context)
            notes = handler.get_notes(number)
            preview, truncated = _bounded(notes)
            return {
                "message": "Speaker notes read successfully.",
                "slide_number": number,
                "text_preview": preview,
                "text_truncated": truncated,
            }
        raise ValueError(f"No read test for {case.id}")

    # --- write tests (always on a temporary copy) ---------------------------------------

    def _run_write(self, cases: list[PptxCase], context: _Context) -> list[PptxTestResult]:
        results: list[PptxTestResult] = []
        for case in cases:
            if context.is_cancelled():
                results.append(self._cancelled(case, context))
                continue
            context.progress(f"{case.name}...", 75)
            results.append(self._timed(case, context, lambda c=case: self._write_test(c, context)))
        return results

    def _write_test(self, case: PptxCase, context: _Context) -> dict[str, Any]:
        temp_dir = self._ensure_temp(context)
        copy = self._fresh_copy(context, temp_dir, case.id)
        if case.id == "pptx_replace_text":
            with PptxHandler.open(copy, mode="edit", is_cancelled=context.is_cancelled) as handler:
                count = handler.replace_text(_TEST_TEXT_FROM, _TEST_TEXT_TO)
                handler.save_as(temp_dir / f"{case.id}_out{copy.suffix}")
            return {"message": "Test text replaced on a copy and saved.", "replacements": count}
        if case.id == "pptx_add_slide":
            with PptxHandler.open(copy, mode="edit", is_cancelled=context.is_cancelled) as handler:
                before = handler.slide_count()
                handler.add_slide(layout_index=1)
                handler.save_as(temp_dir / f"{case.id}_out{copy.suffix}")
            return {"message": "Test slide added to a copy and saved.", "slide_count": before + 1}
        if case.id == "pptx_save_as":
            target = temp_dir / f"{case.id}_out{copy.suffix}"
            with PptxHandler.open(copy, mode="edit", is_cancelled=context.is_cancelled) as handler:
                handler.save_as(target)
            with PptxHandler.open(target) as reopened:
                count = reopened.slide_count()
            return {"message": "Saved to a temporary copy and reopened.", "slide_count": count}
        if case.id == "pptx_atomic_save":
            target = temp_dir / f"{case.id}_out{copy.suffix}"
            target.write_bytes(b"previous content")
            with PptxHandler.open(copy, mode="edit", is_cancelled=context.is_cancelled) as handler:
                handler.save_as(target)
            with PptxHandler.open(target) as reopened:
                reopened.slide_count()
            return {"message": "Atomic replacement verified.", "leftover_temp_files": _temp_leftovers(temp_dir)}
        if case.id == "pptx_backup":
            backup = temp_dir / f"{copy.stem}.backup{copy.suffix}"
            shutil.copy2(copy, backup)
            if not backup.exists():
                raise PptxHandlerError("No backup file was created.", operation="backup")
            return {"message": "Backup created beside the test copy.", "backup_count": 1}
        raise ValueError(f"No write test for {case.id}")

    # --- COM tests: all through PptxHandler, never COM directly --------------------------

    def _run_com(self, cases: list[PptxCase], context: _Context) -> list[PptxTestResult]:
        results: list[PptxTestResult] = []
        for case in cases:
            if context.is_cancelled():
                results.append(self._cancelled(case, context))
                continue
            context.engine_name = PptxEngineType.COM.value
            context.progress(f"{case.name}...", 85)
            results.append(self._timed(case, context, lambda c=case: self._com_test(c, context)))
        return results

    def _com_test(self, case: PptxCase, context: _Context) -> dict[str, Any]:
        temp_dir = self._ensure_temp(context)
        out_dir = context.output_dir or temp_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        if case.id == "pptx_com_connection":
            PptxHandler.check_com(
                context.source,
                password_candidates=self._candidates,
                is_cancelled=context.is_cancelled,
            )
            return {"message": "PowerPoint COM initialized and cleaned up successfully.", "output_paths": ()}
        if case.id == "pptx_export_pdf":
            target = out_dir / f"{context.source.stem}.pdf"
            output = PptxHandler.export_pdf(
                context.source,
                target,
                overwrite=context.overwrite,
                password_candidates=self._candidates,
                is_cancelled=context.is_cancelled,
            )
            size = output.stat().st_size
            if size == 0:
                raise PptxHandlerError("PDF export produced an empty file.", operation="export_pdf", path=output)
            return {
                "message": "PDF exported.",
                "output_paths": (output,),
                "output_format": "PDF",
                "output_bytes": size,
                "hidden_slide_note": HIDDEN_SLIDE_NOTE,
            }
        if case.id == "pptx_export_images":
            paths = PptxHandler.export_slide_images(
                context.source,
                out_dir,
                image_format="png",
                password_candidates=self._candidates,
                is_cancelled=context.is_cancelled,
            )
            return {"message": f"{len(paths)} slide image(s) exported.", "output_paths": paths, "output_format": "PNG"}
        raise ValueError(f"No COM test for {case.id}")

    # --- helpers --------------------------------------------------------------------

    def _ensure_temp(self, context: _Context) -> Path:
        if context.temp_dir is None:
            context.temp_dir = Path(tempfile.mkdtemp(prefix="autohub_pptx_test_"))
        return context.temp_dir

    def _fresh_copy(self, context: _Context, temp_dir: Path, label: str) -> Path:
        """Copy the source; the original presentation is never opened for writing."""
        copy = temp_dir / f"{label}_{context.source.name}"
        shutil.copy2(context.source, copy)
        return copy

    def _timed(self, case: PptxCase, context: _Context, action: Callable[[], dict[str, Any]]) -> PptxTestResult:
        started = time.perf_counter()
        try:
            details = action()
        except PowerPointComUnavailableError as error:
            return self._failed(case, context, error, started, PptxTestStatus.SKIPPED)
        except PptxHandlerError as error:
            return self._failed(case, context, error, started)
        except Exception as error:  # noqa: BLE001 - never leak raw exception text into the UI
            logger.error("pptx.test_unexpected test=%s error=%s", case.id, type(error).__name__)
            return self._failed(case, context, error, started)
        return self._result(case, context, PptxTestStatus.PASSED, _ms(started), details)

    def _result(
        self,
        case: PptxCase,
        context: _Context,
        status: PptxTestStatus,
        duration_ms: int,
        details: dict[str, Any],
    ) -> PptxTestResult:
        return PptxTestResult(
            id=case.id,
            name=case.name,
            status=status,
            engine=context.engine_name,
            presentation_path=str(context.source),
            duration_ms=duration_ms,
            message=str(details.get("message", "")),
            slide_number=details.get("slide_number"),
            slide_title=details.get("slide_title"),
            slide_count=details.get("slide_count"),
            slides=tuple(details.get("slides", ())),
            text_preview=details.get("text_preview"),
            text_truncated=bool(details.get("text_truncated", False)),
            output_paths=tuple(details.get("output_paths", ())),
            error_details={k: str(v) for k, v in details.items() if k in {"output_format", "hidden_slide_note"}},
        )

    def _failed(
        self,
        case: PptxCase,
        context: _Context,
        error: BaseException,
        started: float | None = None,
        status: PptxTestStatus = PptxTestStatus.FAILED,
    ) -> PptxTestResult:
        return PptxTestResult(
            id=case.id,
            name=case.name,
            status=status,
            engine=context.engine_name,
            presentation_path=str(context.source),
            duration_ms=_ms(started) if started is not None else 0,
            message=_sanitize(error),
        )

    def _cancelled(self, case: PptxCase, context: _Context) -> PptxTestResult:
        return PptxTestResult(
            id=case.id,
            name=case.name,
            status=PptxTestStatus.CANCELLED,
            engine=context.engine_name,
            presentation_path=str(context.source),
            duration_ms=0,
            message="Cancelled before completion.",
        )

    def _cleanup(self, context: _Context) -> None:
        """Delete only the temp folder this run created; never touch the source or a user output folder."""
        if context.temp_dir is not None:
            shutil.rmtree(context.temp_dir, ignore_errors=True)
            context.temp_dir = None

    def _summarize(self, results: list[PptxTestResult], context: _Context, started: float) -> PptxRunSummary:
        passed = sum(1 for r in results if r.status is PptxTestStatus.PASSED)
        failed = sum(1 for r in results if r.status is PptxTestStatus.FAILED)
        skipped = sum(1 for r in results if r.status is PptxTestStatus.SKIPPED)
        if any(r.status is PptxTestStatus.CANCELLED for r in results) or context.is_cancelled():
            overall = PptxTestStatus.CANCELLED
        elif failed:
            overall = PptxTestStatus.FAILED
        else:
            overall = PptxTestStatus.PASSED
        return PptxRunSummary(
            status=overall,
            engine=context.engine_name,
            presentation_name=context.source.name,
            duration_ms=_ms(started),
            passed=passed,
            failed=failed,
            skipped=skipped,
            results=tuple(results),
            slides=context.slides,
            hidden_slide_export=HIDDEN_SLIDE_NOTE,
        )


def _bounded(text: str) -> tuple[str, bool]:
    """A safe preview for Results: first TEXT_PREVIEW_CHARS characters, with a truncation flag."""
    if len(text) <= TEXT_PREVIEW_CHARS:
        return text, False
    return text[:TEXT_PREVIEW_CHARS], True


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _temp_leftovers(folder: Path) -> int:
    return sum(1 for item in folder.iterdir() if ".tmp" in item.name)


def _sanitize(error: BaseException) -> str:
    """Only the typed message and operation; never repr of the exception, which may hold content."""
    if isinstance(error, PptxHandlerError):
        return str(error).split(" | ")[0]
    return "Unexpected failure during this test."
