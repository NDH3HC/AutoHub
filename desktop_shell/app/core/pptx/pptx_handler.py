"""Engine-independent PowerPoint facade. No module-specific logic; callers receive plain models only.

Encrypted presentations are decrypted in memory first, then a temporary decrypted copy is opened. The original
file is never passed to an engine, and the temporary copy is removed in close() and on every failure path.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.core.office import encrypted_office
from app.core.office.office_errors import (
    OfficeEncryptionRequired,
    OfficeFileUnreadable,
    OfficeFileUnsupported,
    OfficeOperationCancelled,
    OfficePasswordRejected,
)
from app.core.pptx.pptx_errors import (
    PresentationNotFoundError,
    PresentationPasswordRejectedError,
    PresentationPasswordRequiredError,
    PptxHandlerError,
    PptxOperationCancelled,
    PptxSaveError,
    UnsupportedPresentationError,
)
from app.core.pptx.pptx_detailed_models import SlideElements
from app.core.pptx.pptx_logging import logger, safe_file_name
from app.core.pptx.pptx_models import PptxEngineType, PresentationInfo, ShapeInfo, SlideInfo, TableInfo
from app.core.pptx.pptx_options import PRESENTATION_EXTENSIONS, PptxOpenOptions
from app.core.pptx.powerpoint_com_engine import PowerPointComEngine
from app.core.pptx.python_pptx_engine import PythonPptxEngine

PasswordCandidates = Callable[[], tuple[str, ...]]
_ENCRYPTED_MESSAGE = (
    "This PowerPoint presentation is password protected. Add a password in Settings > Privacy and try again."
)
_REJECTED_MESSAGE = "Unable to open the protected PowerPoint presentation using the configured passwords."


class PptxHandler:
    """One presentation session. Create one per operation in the owning worker thread; never share it."""

    def __init__(
        self,
        path: Path,
        engine: PythonPptxEngine,
        engine_type: PptxEngineType,
        temp_copy: Path | None,
        *,
        editable: bool,
    ) -> None:
        self._path = path
        self._engine = engine
        self._engine_type = engine_type
        self._temp_copy = temp_copy
        self._editable = editable
        self._closed = False
        self.protected = temp_copy is not None

    @classmethod
    def open(
        cls,
        path: str | Path,
        mode: str = "read",
        engine: str = "auto",
        options: PptxOpenOptions | None = None,
        *,
        is_cancelled: Callable[[], bool] | None = None,
        password_candidates: PasswordCandidates | None = None,
    ) -> PptxHandler:
        if mode not in {"read", "edit"}:
            raise ValueError("mode must be 'read' or 'edit'.")
        resolved = Path(path)
        supplied = options or PptxOpenOptions()
        # Validate the caller's own flags before the mode overrides them, so a conflict is rejected, not hidden.
        supplied.validate(resolved)
        requested = replace(
            supplied,
            read_only=mode == "read",
            editable=mode == "edit",
            engine=PptxEngineType(engine),
        )
        requested.validate(resolved)
        if not resolved.exists():
            raise PresentationNotFoundError("Presentation file was not found.", operation="open", path=resolved)

        cancelled = is_cancelled or (lambda: False)
        temp_copy: Path | None = None
        try:
            if encrypted_office.is_encrypted(resolved):
                temp_copy = _decrypt_to_temp(resolved, requested, password_candidates, cancelled)
            open_path = temp_copy or resolved
            logger.info(
                "pptx.open engine=python-pptx file=%s protected=%s",
                safe_file_name(resolved),
                temp_copy is not None,
            )
            engine_instance = PythonPptxEngine(open_path)
            engine_instance.open()
        except BaseException:
            _remove_temp(temp_copy)
            raise
        return cls(resolved, engine_instance, PptxEngineType.PYTHON_PPTX, temp_copy, editable=requested.editable)

    def __enter__(self) -> PptxHandler:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @property
    def engine_type(self) -> PptxEngineType:
        return self._engine_type

    def close(self) -> None:
        """Release the engine, then delete the decrypted temporary copy. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        try:
            self._engine.close()
        finally:
            _remove_temp(self._temp_copy)
            self._temp_copy = None

    # --- read ----------------------------------------------------------------------------

    def info(self) -> PresentationInfo:
        return self._live().info()

    def slide_count(self) -> int:
        return self._live().slide_count()

    def list_slides(self) -> tuple[SlideInfo, ...]:
        return self._live().list_slides()

    def get_slide_info(self, number: int) -> SlideInfo:
        return self._live().get_slide_info(number)

    def get_slide_title(self, number: int) -> str:
        return self._live().get_slide_title(number)

    def get_slide_text(self, number: int) -> str:
        return self._live().get_slide_text(number)

    def get_shapes(self, number: int) -> tuple[ShapeInfo, ...]:
        return self._live().get_shapes(number)

    def get_tables(self, number: int) -> tuple[TableInfo, ...]:
        return self._live().get_tables(number)

    def get_notes(self, number: int) -> str:
        return self._live().get_notes(number)

    def get_slide_elements_detailed(self, number: int) -> SlideElements:
        """Text blocks and tables with source provenance, including grouped shapes. Additive; no ranking."""
        return self._live().get_slide_elements_detailed(number)

    def find_text(self, needle: str) -> tuple[tuple[int, str], ...]:
        return self._live().find_text(needle)

    # --- write (in memory until save) -------------------------------------------------------

    def replace_text(self, needle: str, replacement: str) -> int:
        self._require_editable("replace_text")
        return self._live().replace_text(needle, replacement)

    def replace_placeholder(self, number: int, placeholder_name: str, text: str) -> None:
        self._require_editable("replace_placeholder")
        self._live().replace_placeholder(number, placeholder_name, text)

    def add_slide(self, layout_index: int = 1) -> int:
        self._require_editable("add_slide")
        return self._live().add_slide(layout_index)

    def remove_slide(self, number: int) -> None:
        self._require_editable("remove_slide")
        self._live().remove_slide(number)

    def reorder_slide(self, number: int, new_number: int) -> None:
        self._require_editable("reorder_slide")
        self._live().reorder_slide(number, new_number)

    def save_as(self, destination: str | Path) -> Path:
        """Write the presentation to a new file. The source and any temporary copy are never the target."""
        target = Path(destination)
        if target.suffix.lower() not in PRESENTATION_EXTENSIONS:
            raise UnsupportedPresentationError("Destination must be a .pptx or .pptm file.", operation="save_as", path=target)
        if target.resolve() == self._path.resolve():
            raise PptxHandlerError("Save As cannot overwrite the source presentation.", operation="save_as", path=target)
        self._live()
        temp = _sibling_temp(target)
        try:
            self._engine.save(temp)
            _verify_reopens(temp)
            os.replace(temp, target)
        except PptxHandlerError:
            _remove_save_temp(temp)
            raise
        except OSError as error:
            _remove_save_temp(temp)
            raise PptxSaveError("The presentation could not be saved; the original was kept.", operation="save_as", path=target) from error
        except BaseException:
            _remove_save_temp(temp)
            raise
        return target

    # --- native PowerPoint operations (COM, one-shot per call) ---------------------------

    @staticmethod
    def export_pdf(
        source: str | Path,
        output_path: str | Path,
        *,
        overwrite: bool = False,
        password_candidates: PasswordCandidates | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> Path:
        """Export to PDF through PowerPoint. PowerPoint's PDF export omits hidden slides by default."""
        target = _validated_output(output_path, ".pdf", overwrite=overwrite, operation="export_pdf")
        return _com_session(
            source,
            lambda engine: engine.export_pdf(target),
            password_candidates=password_candidates,
            is_cancelled=is_cancelled,
            operation="export_pdf",
        )

    @staticmethod
    def export_slide_images(
        source: str | Path,
        output_dir: str | Path,
        *,
        image_format: str = "png",
        slides: tuple[int, ...] | None = None,
        password_candidates: PasswordCandidates | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> tuple[Path, ...]:
        """Export selected slides as PNG or JPG through PowerPoint; returns the paths in slide order."""
        directory = Path(output_dir)
        if not directory.is_dir():
            raise PptxHandlerError("Output folder does not exist.", operation="export_slide_images", path=directory)
        return _com_session(
            source,
            lambda engine: engine.export_slide_images(directory, image_format=image_format, slides=slides),
            password_candidates=password_candidates,
            is_cancelled=is_cancelled,
            operation="export_slide_images",
        )

    @staticmethod
    def check_com(
        source: str | Path,
        *,
        password_candidates: PasswordCandidates | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        """Start a private PowerPoint instance, open the presentation, and clean up. Raises on any failure."""
        _com_session(
            source,
            lambda engine: engine.connection_check(),
            password_candidates=password_candidates,
            is_cancelled=is_cancelled,
            operation="com_connection",
        )

    # --- helpers ---------------------------------------------------------------------------

    def _live(self) -> Any:
        if self._closed:
            raise PptxHandlerError("Presentation is closed.", operation="access", path=self._path)
        return self._engine

    def _require_editable(self, operation: str) -> None:
        if self._closed:
            raise PptxHandlerError("Presentation is closed.", operation=operation, path=self._path)
        if not self._editable:
            raise PptxHandlerError("Presentation was opened read-only.", operation=operation, path=self._path)


def _decrypt_to_temp(
    path: Path,
    options: PptxOpenOptions,
    password_candidates: PasswordCandidates | None,
    cancelled: Callable[[], bool],
) -> Path:
    """Decrypt in memory with ordered candidates, then write a temporary copy that keeps the extension."""
    explicit = (options.password,) if options.password else ()
    configured = password_candidates() if password_candidates is not None else ()
    candidates = tuple(dict.fromkeys((*explicit, *configured)))
    try:
        decrypted = encrypted_office.decrypt_with_candidates(
            path,
            candidates,
            is_cancelled=cancelled,
            on_attempt=lambda index, total: logger.info("Trying configured PowerPoint credential %d of %d.", index, total),
            on_rejected=lambda: logger.info("Credential rejected."),
        )
    except OfficeEncryptionRequired as error:
        raise PresentationPasswordRequiredError(_ENCRYPTED_MESSAGE, operation="open", path=path) from error
    except OfficePasswordRejected as error:
        raise PresentationPasswordRejectedError(_REJECTED_MESSAGE, operation="open", path=path) from error
    except OfficeFileUnsupported as error:
        raise UnsupportedPresentationError(
            "Encrypted presentation could not be read. The file may be damaged or in an unsupported format.",
            operation="open",
            path=path,
        ) from error
    except OfficeFileUnreadable as error:
        raise PresentationNotFoundError("Presentation file could not be read.", operation="open", path=path) from error
    except OfficeOperationCancelled as error:
        raise PptxOperationCancelled("Operation was cancelled.", operation="open", path=path) from error
    return _write_temp(decrypted, path)


def _write_temp(decrypted: bytes, original: Path) -> Path:
    """Random name, original extension, system temp folder; the caller must remove it."""
    handle, name = tempfile.mkstemp(prefix="autohub_pptx_", suffix=original.suffix.lower())
    temp = Path(name)
    try:
        with os.fdopen(handle, "wb") as target:
            target.write(decrypted)
    except BaseException:
        _remove_temp(temp)
        raise
    logger.info("Opening temporary decrypted presentation.")
    return temp


def _validated_output(output_path: str | Path, suffix: str, *, overwrite: bool, operation: str) -> Path:
    target = Path(output_path)
    if target.suffix.lower() != suffix:
        raise PptxHandlerError(f"Output must use the {suffix} extension.", operation=operation, path=target)
    if not target.parent.is_dir():
        raise PptxHandlerError("Output folder does not exist.", operation=operation, path=target)
    if target.exists() and not overwrite:
        raise PptxHandlerError("Output already exists and overwrite is not allowed.", operation=operation, path=target)
    return target


def _com_session(
    source: str | Path,
    action: Callable[[Any], Any],
    *,
    password_candidates: PasswordCandidates | None,
    is_cancelled: Callable[[], bool] | None,
    operation: str,
) -> Any:
    """Run one COM action on a decrypted copy when needed; PowerPoint never receives the encrypted original."""
    path = Path(source)
    if not path.exists():
        raise PresentationNotFoundError("Presentation file was not found.", operation=operation, path=path)
    cancelled = is_cancelled or (lambda: False)
    temp_copy: Path | None = None
    try:
        if encrypted_office.is_encrypted(path):
            temp_copy = _decrypt_to_temp(path, PptxOpenOptions(), password_candidates, cancelled)
        with PowerPointComEngine(temp_copy or path, is_cancelled=cancelled) as engine:
            engine.open()
            return action(engine)
    finally:
        _remove_temp(temp_copy)


def _sibling_temp(target: Path) -> Path:
    """A temp file beside the target so os.replace stays on one volume; the target is untouched until swapped."""
    handle, name = tempfile.mkstemp(prefix=f".{target.stem}.", suffix=f".tmp{target.suffix}", dir=str(target.parent))
    os.close(handle)
    return Path(name)


def _verify_reopens(temp: Path) -> None:
    """A saved file must reopen before it replaces the destination; otherwise the save fails."""
    probe = PythonPptxEngine(temp)
    try:
        probe.open()
    except PptxHandlerError as error:
        raise PptxHandlerError("Saved presentation could not be verified; the original was kept.", operation="save_as") from error
    finally:
        probe.close()


def _remove_save_temp(temp: Path) -> None:
    """Delete an unfinished save temp file. Never raises: cleanup must not hide the real result."""
    try:
        temp.unlink(missing_ok=True)
    except OSError:
        logger.error("Temporary save file could not be removed.")


def _remove_temp(temp: Path | None) -> None:
    """Delete the decrypted copy. Never raises: cleanup must not hide the real result."""
    if temp is None:
        return
    try:
        temp.unlink(missing_ok=True)
        logger.info("Temporary decrypted presentation removed.")
    except OSError:
        logger.error("Temporary decrypted presentation could not be removed.")
