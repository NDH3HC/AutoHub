"""Typed workbook options with early validation of incompatible combinations."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.core.excel.excel_errors import InvalidOptionsError
from app.core.excel.excel_models import ExcelEngineType

WORKBOOK_EXTENSIONS = frozenset({".xlsx", ".xlsm"})
MACRO_EXTENSIONS = frozenset({".xlsm"})


@dataclass(frozen=True, slots=True)
class ExcelOpenOptions:
    read_only: bool = True
    data_only: bool = False
    keep_vba: bool = False
    keep_links: bool = True
    editable: bool = False
    password: str | None = field(default=None, repr=False)
    use_existing_excel_instance: bool = False
    visible: bool = False
    update_links: bool = False
    recalculate: bool = False
    create_backup: bool = True
    atomic_save: bool = True
    engine: ExcelEngineType = ExcelEngineType.AUTO

    def validate(self, path: Path) -> None:
        suffix = path.suffix.lower()
        if suffix not in WORKBOOK_EXTENSIONS:
            raise InvalidOptionsError(
                "Only .xlsx and .xlsm workbooks are supported.",
                operation="open",
                path=path,
            )
        if self.read_only and self.editable:
            raise InvalidOptionsError(
                "read_only and editable cannot both be enabled.",
                operation="open",
                path=path,
            )
        if self.keep_vba and suffix not in MACRO_EXTENSIONS:
            raise InvalidOptionsError(
                "keep_vba applies only to .xlsm workbooks.",
                operation="open",
                path=path,
            )
        if self.recalculate and self.engine is ExcelEngineType.OPENPYXL:
            raise InvalidOptionsError(
                "Recalculation requires the COM engine; openpyxl does not calculate formulas.",
                operation="open",
                path=path,
            )
        if self.use_existing_excel_instance and self.engine is ExcelEngineType.OPENPYXL:
            raise InvalidOptionsError(
                "Attaching to an open Excel instance requires the COM engine.",
                operation="open",
                path=path,
            )

    def describe(self) -> dict[str, bool | str]:
        """Non-sensitive option summary for logging; never includes the password."""
        return {
            "read_only": self.read_only,
            "data_only": self.data_only,
            "keep_vba": self.keep_vba,
            "editable": self.editable,
            "recalculate": self.recalculate,
            "create_backup": self.create_backup,
            "atomic_save": self.atomic_save,
            "engine_requested": self.engine.value,
            "password_supplied": self.password is not None,
        }
