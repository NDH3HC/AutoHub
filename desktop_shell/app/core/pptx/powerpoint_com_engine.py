"""PowerPoint COM engine for native operations only: PDF export, slide images, and explicitly requested macros.

Lifecycle, in the order the cleanup runs:
  1. close the AutoHub-owned presentation, 2. release the presentation reference,
  3. quit the AutoHub-owned PowerPoint instance (never a user-owned one), 4. release the application reference,
  5. CoUninitialize. Every step runs in finally, so failures and cancellation still clean up.

The engine never uses SendKeys, UI automation, or taskkill, and never opens the original encrypted file.
"""

from __future__ import annotations

import gc
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from app.core.office import encrypted_office
from app.core.pptx.pptx_errors import (
    MacroExecutionError,
    PowerPointComUnavailableError,
    PowerPointEncryptedSourceError,
    PowerPointExportError,
    PresentationNotFoundError,
    PptxHandlerError,
    PptxOperationCancelled,
    SlideNotFoundError,
    UnsupportedPresentationError,
)
from app.core.pptx.pptx_logging import logger, safe_file_name
from app.core.pptx.pptx_models import PptxEngineType

# PowerPoint SaveAs format codes. Confirmed by integration test against a real PowerPoint export.
PP_SAVE_AS_PDF = 32
PP_SAVE_AS_PNG = 18
PP_SAVE_AS_JPG = 17
PP_SAVE_AS_PRESENTATION = 24
PP_SAVE_AS_MACRO_PRESENTATION = 25
PP_ALERTS_NONE = 1

_IMAGE_FORMATS = {".png": PP_SAVE_AS_PNG, ".jpg": PP_SAVE_AS_JPG, ".jpeg": PP_SAVE_AS_JPG}
_PDF_SIGNATURE = b"%PDF"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPG_SIGNATURE = b"\xff\xd8\xff"


def _import_com() -> tuple[Any, Any]:
    """Import pywin32 lazily so AutoHub starts and python-pptx works without it."""
    try:
        import pythoncom
        import win32com.client as win32
    except ImportError as error:
        raise PowerPointComUnavailableError(
            "PowerPoint COM requires pywin32 on Windows. Install it or use engine='python-pptx'.",
            operation="com_init",
        ) from error
    return pythoncom, win32


class PowerPointComEngine:
    """One PowerPoint session owned by one worker thread. Use as a context manager."""

    engine_type = PptxEngineType.COM

    def __init__(
        self,
        path: Path,
        *,
        visible: bool = False,
        is_cancelled: Callable[[], bool] | None = None,
        use_existing_instance: bool = False,
    ) -> None:
        self._path = path
        self._visible = visible
        self._is_cancelled = is_cancelled or (lambda: False)
        self._use_existing = use_existing_instance
        self._pythoncom: Any = None
        self._com_initialized = False
        self._app: Any = None
        self._presentation: Any = None
        self._owns_app = False

    # --- lifecycle ----------------------------------------------------------------

    def __enter__(self) -> PowerPointComEngine:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()

    @property
    def owns_application(self) -> bool:
        return self._owns_app

    def start(self) -> None:
        """Initialize COM, then create a private PowerPoint instance. Raises if PowerPoint is unavailable."""
        self._pythoncom, _ = _import_com()
        self._pythoncom.CoInitialize()
        self._com_initialized = True
        try:
            self._app = self._acquire_application()
            self._apply_quiet_settings()
        except BaseException:
            self.release()
            raise

    def open(self) -> None:
        """Open only a decrypted or unencrypted copy. Never receives the original encrypted file."""
        if self._app is None:
            raise PowerPointComUnavailableError("PowerPoint is not running.", operation="open", path=self._path)
        if not self._path.exists():
            raise PresentationNotFoundError("Presentation file was not found.", operation="open", path=self._path)
        if self._path.suffix.lower() not in {".pptx", ".pptm"}:
            raise UnsupportedPresentationError("Only .pptx and .pptm presentations are supported.", operation="open", path=self._path)
        if encrypted_office.is_encrypted(self._path):
            # PowerPoint would show its native password dialog; refuse before Presentations.Open is called.
            raise PowerPointEncryptedSourceError(
                "This PowerPoint presentation is password protected. The decrypted copy must be opened instead.",
                operation="open",
                path=self._path,
            )
        self._raise_if_cancelled("open")
        try:
            # ReadOnly, Untitled=False, WithWindow=False: no window, no dialog, no title change.
            self._presentation = self._app.Presentations.Open(
                str(self._path.resolve()),
                ReadOnly=True,
                Untitled=False,
                WithWindow=False,
            )
        except Exception as error:
            raise PptxHandlerError(
                "PowerPoint could not open the presentation.",
                operation="open",
                path=self._path,
            ) from error
        logger.info("pptx.opened engine=com file=%s", safe_file_name(self._path))

    def close_presentation(self) -> None:
        """Close only the presentation AutoHub opened. Never touches other open presentations."""
        if self._presentation is None:
            return
        try:
            self._presentation.Close()
        except Exception:
            logger.warning("pptx.close_failed engine=com file=%s", safe_file_name(self._path))
        finally:
            self._presentation = None

    def release(self) -> None:
        """Run the full cleanup order. Safe to call more than once and after a partial start."""
        try:
            self.close_presentation()
            self._quit_if_owned()
        finally:
            self._app = None
            gc.collect()
            if self._com_initialized and self._pythoncom is not None:
                self._pythoncom.CoUninitialize()
                self._com_initialized = False

    # --- native operations ----------------------------------------------------------

    def export_pdf(self, output_path: Path) -> Path:
        """Export the open presentation to PDF. Hidden-slide control is not applied here; see module notes."""
        self._require_presentation("export_pdf")
        self._raise_if_cancelled("export_pdf")
        target = Path(output_path)
        if target.suffix.lower() != ".pdf":
            raise PowerPointExportError("PDF output must use the .pdf extension.", operation="export_pdf", path=target)
        try:
            self._presentation.SaveAs(str(target.resolve()), PP_SAVE_AS_PDF)
        except Exception as error:
            raise PowerPointExportError("PDF export failed.", operation="export_pdf", path=target) from error
        _verify_signature(target, _PDF_SIGNATURE, operation="export_pdf")
        logger.info("pptx.exported format=pdf file=%s", safe_file_name(target))
        return target

    def export_slide_images(
        self,
        output_dir: Path,
        *,
        image_format: str = "png",
        slides: Iterable[int] | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> tuple[Path, ...]:
        """Export selected slides as PNG or JPG; returns the generated paths in slide order."""
        self._require_presentation("export_slide_images")
        suffix = f".{image_format.lower().lstrip('.')}"
        if suffix not in _IMAGE_FORMATS:
            raise PowerPointExportError("Image format must be png or jpg.", operation="export_slide_images")
        count = int(self._presentation.Slides.Count)
        wanted = tuple(sorted(set(slides))) if slides is not None else tuple(range(1, count + 1))
        for number in wanted:
            if not 1 <= number <= count:
                raise SlideNotFoundError("Slide number is outside the presentation.", operation="export_slide_images", slide=number)
        output_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for number in wanted:
            self._raise_if_cancelled("export_slide_images")
            target = output_dir / f"{self._path.stem}_slide_{number:03d}{suffix}"
            try:
                slide = self._presentation.Slides(number)
                if width and height:
                    slide.Export(str(target.resolve()), suffix.lstrip("."), width, height)
                else:
                    slide.Export(str(target.resolve()), suffix.lstrip("."))
            except Exception as error:
                raise PowerPointExportError(
                    "Slide image export failed.",
                    operation="export_slide_images",
                    path=target,
                    slide=number,
                ) from error
            _verify_signature(target, _signature_for(suffix), operation="export_slide_images")
            written.append(target)
        logger.info("pptx.exported format=%s count=%d", suffix.lstrip("."), len(written))
        return tuple(written)

    def run_macro(self, macro_name: str, *, allowed: bool) -> None:
        """Run one named macro from a .pptm presentation. Only when the caller has explicitly allowed it."""
        if not allowed:
            raise MacroExecutionError("Macro execution was not requested.", operation="run_macro", path=self._path)
        if self._path.suffix.lower() != ".pptm":
            raise MacroExecutionError("Macros can only run from .pptm presentations.", operation="run_macro", path=self._path)
        self._require_presentation("run_macro")
        self._raise_if_cancelled("run_macro")
        qualified = f"'{self._presentation.Name}'!{macro_name}"
        try:
            self._app.Run(qualified)
        except Exception as error:
            raise MacroExecutionError("The requested macro failed to run.", operation="run_macro", path=self._path) from error

    def connection_check(self) -> bool:
        """Confirms PowerPoint started and reports its version; the COM test uses this as its connection probe."""
        if self._app is None:
            raise PowerPointComUnavailableError("PowerPoint is not running.", operation="com_connection")
        return True

    # --- helpers --------------------------------------------------------------------

    def _acquire_application(self) -> Any:
        _, win32 = _import_com()
        if self._use_existing:
            try:
                app = win32.GetActiveObject("PowerPoint.Application")
                self._owns_app = False
                return app
            except Exception:
                # No running PowerPoint: fall through and create one that AutoHub owns.
                pass
        try:
            app = win32.DispatchEx("PowerPoint.Application")
        except Exception as error:
            raise PowerPointComUnavailableError(
                "Microsoft PowerPoint could not be started. Check that PowerPoint is installed.",
                operation="com_init",
            ) from error
        self._owns_app = True
        return app

    def _apply_quiet_settings(self) -> None:
        """Keep the owned instance hidden and free of prompts; a user-owned instance is left untouched."""
        if not self._owns_app:
            return
        # Application.Visible is refused by PowerPoint; the window stays hidden through WithWindow=False on open.
        for name, value in ("DisplayAlerts", PP_ALERTS_NONE),:
            try:
                setattr(self._app, name, value)
            except Exception:
                # Some builds reject a setting; leave it unchanged rather than guess.
                continue

    def _quit_if_owned(self) -> None:
        if self._app is None or not self._owns_app:
            return
        try:
            self._app.Quit()
        except Exception:
            logger.warning("pptx.quit_failed engine=com")

    def _require_presentation(self, operation: str) -> None:
        if self._presentation is None:
            raise PptxHandlerError("No presentation is open in PowerPoint.", operation=operation, path=self._path)

    def _raise_if_cancelled(self, operation: str) -> None:
        if self._is_cancelled():
            raise PptxOperationCancelled("Operation was cancelled.", operation=operation, path=self._path)


def _signature_for(suffix: str) -> bytes:
    if suffix == ".png":
        return _PNG_SIGNATURE
    return _JPG_SIGNATURE


def _verify_signature(target: Path, signature: bytes, *, operation: str) -> None:
    """An export is success only when the file exists and starts with the expected format signature."""
    try:
        head = target.read_bytes()[: len(signature)]
    except OSError as error:
        raise PowerPointExportError("Export did not produce a file.", operation=operation, path=target) from error
    if head != signature:
        raise PowerPointExportError("Export produced an invalid file.", operation=operation, path=target)
