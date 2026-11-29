"""Typed PowerPoint errors. They carry operation, sanitized path, and slide or shape context, never content or secrets."""

from __future__ import annotations

from pathlib import Path


class PptxHandlerError(Exception):
    """Base class for all PowerPoint handling failures."""

    def __init__(
        self,
        message: str,
        *,
        operation: str = "",
        path: Path | str | None = None,
        slide: int | None = None,
        shape: str | None = None,
    ) -> None:
        super().__init__(message)
        self.operation = operation
        self.path = str(path) if path is not None else None
        self.slide = slide
        self.shape = shape

    def __str__(self) -> str:
        parts = [super().__str__()]
        if self.operation:
            parts.append(f"operation={self.operation}")
        if self.slide is not None:
            parts.append(f"slide={self.slide}")
        if self.shape:
            parts.append(f"shape={self.shape}")
        if self.path:
            parts.append(f"path={Path(self.path).name}")
        return " | ".join(parts)


class PresentationNotFoundError(PptxHandlerError):
    """The presentation path does not exist."""


class UnsupportedPresentationError(PptxHandlerError):
    """The file extension or format is not supported."""


class PresentationLockedError(PptxHandlerError):
    """The presentation is open elsewhere or the file system denied access."""


class PresentationCorruptedError(PptxHandlerError):
    """The presentation package is not a readable PowerPoint file."""


class PresentationPasswordRequiredError(PptxHandlerError):
    """The presentation is encrypted and no valid password was supplied."""


class PresentationPasswordRejectedError(PptxHandlerError):
    """Every candidate password was tried and none opened the presentation. Never names a password."""


class SlideNotFoundError(PptxHandlerError):
    """A requested slide number is outside the presentation."""


class ShapeNotFoundError(PptxHandlerError):
    """A requested shape does not exist on the slide."""


class PlaceholderNotFoundError(PptxHandlerError):
    """A requested placeholder does not exist on the slide."""


class PowerPointComUnavailableError(PptxHandlerError):
    """COM was requested but PowerPoint or pywin32 is unavailable."""


class PowerPointEncryptedSourceError(PptxHandlerError):
    """An encrypted original was passed to PowerPoint; only a decrypted temporary copy may be opened."""


class PowerPointExportError(PptxHandlerError):
    """A PDF or image export failed; no partial output is reported as success."""


class MacroExecutionError(PptxHandlerError):
    """A macro requested through COM failed to run."""


class PptxSaveError(PptxHandlerError):
    """Saving failed; the original destination file is preserved."""


class PptxOperationCancelled(PptxHandlerError):
    """The caller cancelled the operation; no partial output was committed."""


class InvalidPptxOptionsError(PptxHandlerError):
    """The requested option combination is incompatible."""
