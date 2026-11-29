"""Generic Excel facade: openpyxl by default, COM only when engine rules require it. No module logic here."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.core.excel import excel_safety
from app.core.excel.com_engine import ComEngine
from app.core.excel.excel_errors import (
    ExcelComUnavailableError,
    ExcelHandlerError,
    ExcelOperationCancelled,
    ExcelSaveError,
    WorkbookCorruptedError,
    WorkbookNotFoundError,
    WorkbookPasswordRequiredError,
)
from app.core.excel.excel_logging import logged_operation, logger, safe_file_name
from app.core.excel.excel_models import (
    CellRange,
    ExcelEngineType,
    ExcelOperationStage,
    HeaderMap,
    ProgressInfo,
    WorkbookInfo,
    WorksheetInfo,
)
from app.core.excel.excel_options import ExcelOpenOptions
from app.core.excel.encrypted_verifier import (
    decrypt_with_candidates,
    is_encrypted,
    remove_temp_workbook,
    write_temp_workbook,
)
from app.core.excel.excel_password_attempts import open_with_candidates
from app.core.excel.excel_utils import build_header_map, normalize_header
from app.core.excel.openpyxl_engine import OpenPyxlEngine
from app.core.security.excel_password_provider import ExcelPasswordProvider, NoPasswordProvider, build_candidates

ProgressCallback = Callable[[ProgressInfo], None]
CancelCheck = Callable[[], bool]
_PROGRESS_EVERY_ROWS = 500


def _never_cancelled() -> bool:
    return False


def _noop_progress(_: ProgressInfo) -> None:
    return None


class ExcelHandler:
    """One workbook session. Create one per operation in the owning worker thread; never share it."""

    def __init__(
        self,
        path: Path,
        options: ExcelOpenOptions,
        engine: OpenPyxlEngine,
        engine_type: ExcelEngineType,
        progress: ProgressCallback,
        is_cancelled: CancelCheck,
    ) -> None:
        self._path = path
        self._options = options
        self._engine = engine
        self._engine_type = engine_type
        self._progress = progress
        self._is_cancelled = is_cancelled
        self._closed = False
        self.protected = False
        self._temp_copy: Path | None = None

    @classmethod
    def open(
        cls,
        path: str | Path,
        mode: str = "read",
        engine: str = "auto",
        options: ExcelOpenOptions | None = None,
        *,
        progress: ProgressCallback = _noop_progress,
        is_cancelled: CancelCheck = _never_cancelled,
        password_provider: ExcelPasswordProvider | None = None,
    ) -> ExcelHandler:
        if mode not in {"read", "edit"}:
            raise ValueError("mode must be 'read' or 'edit'.")
        resolved = Path(path)
        requested = replace(
            options or ExcelOpenOptions(),
            read_only=mode == "read",
            editable=mode == "edit",
            engine=ExcelEngineType(engine),
        )
        requested.validate(resolved)

        encrypted = _is_encrypted_package(resolved)
        temp_copy: Path | None = None
        if encrypted and requested.engine is not ExcelEngineType.OPENPYXL:
            # Decrypt in memory first; Excel only ever receives the temporary plain copy.
            candidates = _ordered_unique((requested.password, *_configured_candidates(password_provider)))
            decrypted = decrypt_with_candidates(resolved, candidates, is_cancelled=is_cancelled)
            temp_copy = write_temp_workbook(decrypted, resolved)
            del decrypted
        open_path = temp_copy or resolved
        try:
            engine_type, reason = _select_engine(requested, encrypted=encrypted, has_passwords=bool(temp_copy))
            with logged_operation("open", resolved, engine_type.value) as context:
                context["reason"] = reason.replace(" ", "_")
                progress(ProgressInfo(ExcelOperationStage.OPENING, 0, message="Opening workbook"))
                if engine_type is ExcelEngineType.COM:
                    worker = _open_com_with_passwords(open_path, requested, is_cancelled, (), encrypted=False)
                else:
                    worker = OpenPyxlEngine(open_path, requested, is_cancelled)
                    try:
                        worker.open()
                    except ExcelHandlerError:
                        worker.close()
                        raise
                context["sheets"] = len(worker.info().sheet_names)
        except BaseException:
            remove_temp_workbook(temp_copy)
            raise
        handler = cls(resolved, requested, worker, engine_type, progress, is_cancelled)
        handler.protected = temp_copy is not None
        handler._temp_copy = temp_copy
        return handler

    def __enter__(self) -> ExcelHandler:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @property
    def path(self) -> Path:
        return self._path

    @property
    def engine(self) -> ExcelEngineType:
        return self._engine_type

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._progress(ProgressInfo(ExcelOperationStage.CLEANING_UP, 100, message="Cleaning up"))
        try:
            self._engine.close()
        finally:
            # Excel must release the file before it is deleted.
            remove_temp_workbook(self._temp_copy)
            self._temp_copy = None

    def info(self) -> WorkbookInfo:
        return self._engine.info()

    def recalculate(self, *, full_rebuild: bool = False) -> None:
        """Native Excel recalculation. Requires a COM session; openpyxl never calculates formulas."""
        self._require_com("recalculate")
        self._raise_if_cancelled("recalculate")
        self._progress(ProgressInfo(ExcelOperationStage.RECALCULATING, 0, message="Recalculating"))
        with logged_operation("recalculate", self._path, self._engine_type.value) as context:
            context["full_rebuild"] = full_rebuild
            self._engine.recalculate(full_rebuild=full_rebuild)
        self._progress(ProgressInfo(ExcelOperationStage.RECALCULATING, 100, message="Recalculated"))

    def run_macro(self, macro_name: str) -> None:
        """Run a named macro. Explicit only; requires a COM session and an .xlsm workbook."""
        self._require_com("run_macro")
        self._raise_if_cancelled("run_macro")
        with logged_operation("run_macro", self._path, self._engine_type.value) as context:
            context["macro"] = macro_name
            self._engine.run_macro(macro_name)

    def _require_com(self, operation: str) -> None:
        if self._engine_type is not ExcelEngineType.COM:
            raise ExcelComUnavailableError(
                f"'{operation}' needs the COM engine. Reopen with engine='com' or recalculate=True.",
                operation=operation,
                path=self._path,
            )

    def list_sheets(self) -> tuple[WorksheetInfo, ...]:
        """Worksheets of the open workbook, from whichever engine is active."""
        return self._engine.list_sheets()

    def has_sheet(self, name: str) -> bool:
        return self._engine.has_sheet(name)

    def read_cell(self, sheet: str, address: str) -> Any:
        return self._engine.read_cell(sheet, address)

    def read_range(self, sheet: str, address: str) -> tuple[tuple[Any, ...], ...]:
        """A 2-D tuple of plain values for the range, with the same shape from either engine."""
        return self._engine.read_range(sheet, address)

    def write_cell(self, sheet: str, address: str, value: Any) -> None:
        self._require_openpyxl("write_cell")
        self._engine.write_cell(sheet, address, value)

    def write_range(self, sheet: str, address: str, values: tuple[tuple[Any, ...], ...]) -> None:
        self._require_openpyxl("write_range")
        self._engine.write_range(sheet, address, values)

    def _require_openpyxl(self, operation: str) -> None:
        if self._engine_type is not ExcelEngineType.OPENPYXL:
            raise ExcelComUnavailableError(
                f"'{operation}' is an openpyxl operation; this session uses the COM engine.",
                operation=operation,
                path=self._path,
            )

    def iter_rows(
        self,
        sheet: str,
        *,
        min_row: int = 1,
        max_row: int | None = None,
        min_col: int = 1,
        max_col: int | None = None,
        values_only: bool = True,
        skip_empty: bool = False,
    ) -> Iterator[tuple[int, Any]]:
        """Stream rows lazily with throttled progress and per-row cancellation."""
        total = self._engine.used_row_count(sheet)
        processed = 0
        self._progress(ProgressInfo(ExcelOperationStage.PROCESSING, 0, worksheet=sheet, total_rows=total))
        for row_number, row in self._engine.iter_rows(
            sheet,
            min_row=min_row,
            max_row=max_row,
            min_col=min_col,
            max_col=max_col,
            values_only=values_only,
            skip_empty=skip_empty,
        ):
            processed += 1
            if processed % _PROGRESS_EVERY_ROWS == 0 and total:
                self._progress(
                    ProgressInfo(
                        ExcelOperationStage.PROCESSING,
                        min(99, processed * 100 // total),
                        worksheet=sheet,
                        processed_rows=processed,
                        total_rows=total,
                    )
                )
            yield row_number, row

    def read_row(self, sheet: str, row: int, *, max_column: int | None = None) -> tuple[Any, ...]:
        return self._engine.read_row_values(sheet, row, 1, max_column)

    def find_headers(self, sheet: str, header_row: int, *, max_column: int | None = None) -> HeaderMap:
        values = self.read_row(sheet, header_row, max_column=max_column)
        return build_header_map(values, header_row=header_row, first_column=1)

    def find_row(self, sheet: str, column: int, value: Any, *, start_row: int = 1) -> int | None:
        """First row whose value in `column` matches `value` after normalization; None if absent."""
        target = normalize_header(value)
        for row_number, row in self.iter_rows(sheet, min_row=start_row, min_col=column, max_col=column):
            if normalize_header(row[0] if row else None) == target:
                return row_number
        return None

    def read_table(self, sheet: str, header_row: int) -> list[dict[str, Any]]:
        """Rows below header_row as dicts keyed by normalized header; blank rows are skipped."""
        header = self.find_headers(sheet, header_row)
        if not header.columns:
            return []
        width = max(header.columns.values())
        records: list[dict[str, Any]] = []
        for _, row in self.iter_rows(sheet, min_row=header_row + 1, max_col=width, skip_empty=True):
            records.append(
                {name: row[index - 1] if index - 1 < len(row) else None for name, index in header.columns.items()}
            )
        return records

    def save(self, *, backup: bool | None = None) -> Path:
        """Save in place: back up first when enabled, then replace the source atomically."""
        create_backup = self._options.create_backup if backup is None else backup
        with logged_operation("save", self._path, self._engine_type.value) as context:
            backup_path = excel_safety.create_backup(self._path) if create_backup else None
            context["backup"] = backup_path.name if backup_path else "none"
            destination = self._save(self._path, backup_path=backup_path)
            context["destination"] = safe_file_name(destination)
        return destination

    def save_as(self, destination: str | Path, *, allow_overwrite: bool = False) -> Path:
        """Save to another path atomically. Writing over the source backs it up first."""
        target = Path(destination)
        excel_safety.validate_destination(target, allow_overwrite=allow_overwrite)
        overwrites_source = target.exists() and _same_file(self._path, target)
        with logged_operation("save_as", target, self._engine_type.value) as context:
            backup_path = excel_safety.create_backup(self._path) if overwrites_source else None
            context["backup"] = backup_path.name if backup_path else "none"
            saved = self._save(target, backup_path=backup_path)
            context["destination"] = safe_file_name(saved)
        return saved

    def _save(self, destination: Path, *, backup_path: Path | None) -> Path:
        self._raise_if_cancelled("save")
        self._progress(ProgressInfo(ExcelOperationStage.SAVING, 0, message="Saving"))
        # Lock before creating the temp file so a refused write leaves nothing behind.
        with excel_safety.write_lock(destination):
            temp = excel_safety.temp_path_for(destination)
            try:
                self._engine.save(temp)
                self._verify_reopenable(temp)
                self._raise_if_cancelled("save")
                excel_safety.replace_atomically(temp, destination)
                if self._engine_type is ExcelEngineType.COM:
                    # SaveAs re-pointed the Excel session at the temp file, so the session ends here.
                    self._engine.close()
            except ExcelHandlerError:
                excel_safety.remove_quietly(temp)
                raise
            except Exception as error:
                excel_safety.remove_quietly(temp)
                raise ExcelSaveError(
                    "Save failed; the original file was preserved.",
                    operation="save",
                    path=destination,
                ) from error
        self._progress(ProgressInfo(ExcelOperationStage.SAVING, 100, message="Saved"))
        if backup_path is not None:
            logger.info("excel.backup created file=%s", backup_path.name)
        return destination

    def _verify_reopenable(self, temp: Path) -> None:
        """Reopen the temp file read-only; a broken save must never replace the destination."""
        if not temp.exists() or temp.stat().st_size == 0:
            raise ExcelSaveError("Saved file was empty; the original file was preserved.", operation="save", path=temp)
        verifier = OpenPyxlEngine(
            temp,
            ExcelOpenOptions(read_only=True, keep_vba=temp.suffix.lower() == ".xlsm"),
            _never_cancelled,
        )
        try:
            verifier.open()
        except (WorkbookCorruptedError, WorkbookNotFoundError) as error:
            raise ExcelSaveError(
                "Saved file failed verification; the original file was preserved.",
                operation="save",
                path=temp,
            ) from error
        finally:
            verifier.close()

    def _raise_if_cancelled(self, operation: str) -> None:
        if self._is_cancelled():
            raise ExcelOperationCancelled("Operation was cancelled.", operation=operation, path=self._path)


def _open_com_with_passwords(
    path: Path,
    options: ExcelOpenOptions,
    is_cancelled: CancelCheck,
    configured: tuple[str, ...],
    *,
    encrypted: bool = False,
) -> Any:
    """Open through COM. Encrypted files never open without a password, so Excel never prompts."""

    def attempt(password: str | None) -> ComEngine:
        session = ComEngine(path, replace(options, password=password), is_cancelled)
        opened = False
        try:
            session.__enter__()
            session.open()
            opened = True
        finally:
            if not opened:
                session.release()
        return session

    if not encrypted:
        try:
            return attempt(None)
        except WorkbookPasswordRequiredError:
            pass
    return open_with_candidates(
        _ordered_unique((options.password, *configured)),
        attempt,
        operation_path=str(path),
        is_cancelled=is_cancelled,
    )


_is_encrypted_package = is_encrypted


def _configured_candidates(provider: ExcelPasswordProvider | None) -> tuple[str, ...]:
    """Configured passwords in saved order, read once per open."""
    return () if provider is None else tuple(provider.get_password_candidates())


def _ordered_unique(values: tuple[str | None, ...]) -> tuple[str, ...]:
    """Drop None and exact duplicates while keeping the first occurrence."""
    return tuple(dict.fromkeys(value for value in values if value))


def _select_engine(
    options: ExcelOpenOptions,
    *,
    encrypted: bool = False,
    has_passwords: bool = False,
) -> tuple[ExcelEngineType, str]:
    """Return the engine and the reason. COM is chosen only where openpyxl cannot do the job."""
    if options.engine is ExcelEngineType.OPENPYXL:
        return ExcelEngineType.OPENPYXL, "explicitly requested"
    if options.engine is ExcelEngineType.COM:
        return ExcelEngineType.COM, "explicitly requested"
    if options.recalculate:
        return ExcelEngineType.COM, "native recalculation required"
    if options.use_existing_excel_instance:
        return ExcelEngineType.COM, "attaching to an open Excel instance"
    if encrypted:
        # COM either opens with a configured password or raises the required-password error.
        reason = "encrypted workbook with configured passwords" if has_passwords else "encrypted workbook without passwords"
        return ExcelEngineType.COM, reason
    return ExcelEngineType.OPENPYXL, "default for read and normal cell edits"


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False
