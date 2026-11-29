"""Typed presentation options with early validation of incompatible combinations."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.core.pptx.pptx_errors import InvalidPptxOptionsError
from app.core.pptx.pptx_models import PptxEngineType

PRESENTATION_EXTENSIONS = frozenset({".pptx", ".pptm"})
MACRO_EXTENSIONS = frozenset({".pptm"})


@dataclass(frozen=True, slots=True)
class PptxOpenOptions:
    read_only: bool = True
    editable: bool = False
    keep_vba: bool = False
    password: str | None = field(default=None, repr=False)
    engine: PptxEngineType = PptxEngineType.AUTO
    visible: bool = False
    create_backup: bool = True
    atomic_save: bool = True
    preserve_formatting: bool = True
    include_notes: bool = True
    use_existing_powerpoint_instance: bool = False

    def validate(self, path: Path) -> None:
        suffix = path.suffix.lower()
        if suffix not in PRESENTATION_EXTENSIONS:
            raise InvalidPptxOptionsError("Only .pptx and .pptm presentations are supported.", operation="open", path=path)
        if self.read_only and self.editable:
            raise InvalidPptxOptionsError("read_only and editable cannot both be enabled.", operation="open", path=path)
        if self.keep_vba and suffix not in MACRO_EXTENSIONS:
            raise InvalidPptxOptionsError("keep_vba applies only to .pptm presentations.", operation="open", path=path)
        if self.use_existing_powerpoint_instance and self.engine is PptxEngineType.PYTHON_PPTX:
            raise InvalidPptxOptionsError(
                "Attaching to an open PowerPoint instance requires the COM engine.",
                operation="open",
                path=path,
            )

    def describe(self) -> dict[str, bool | str]:
        """Non-sensitive option summary for logging; never includes the password."""
        return {
            "read_only": self.read_only,
            "editable": self.editable,
            "keep_vba": self.keep_vba,
            "visible": self.visible,
            "create_backup": self.create_backup,
            "atomic_save": self.atomic_save,
            "engine_requested": self.engine.value,
            "password_supplied": self.password is not None,
        }
