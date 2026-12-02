"""MasterSheet save service: guarded Save in place, and Save As from the in-memory original. No Qt, no UI logic.

Save writes the source only when all of these hold: the document is dirty, the file on disk still matches the
fingerprint taken at open, the candidate package verifies part by part and cell by cell, and a backup exists. The
candidate replaces the source atomically. The document is marked saved only after the written file is re-read.

Save As builds from the in-memory original bytes, so it works even when the source changed on disk. It never
writes the source. After a successful Save As the session follows the new file.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from app.core.mastersheet.document import CellAddress, MasterSheetDocument
from app.core.mastersheet.output_verifier import OutputVerificationError, verify_candidate
from app.core.mastersheet.package_writer import PackageWriteError, build_patched_package
from app.core.mastersheet.reader import MasterSheetReadError, WorkbookSnapshot, read_master_sheet
from app.core.mastersheet.source_guard import (
    SourceFingerprint,
    fingerprint_bytes,
    fingerprint_file,
    is_unchanged,
    path_key,
)
from app.core.office.office_errors import OfficeFileLocked, OfficeOperationCancelled, OfficeSaveError
from app.core.office.office_safety import (
    create_backup,
    remove_quietly,
    replace_atomically,
    temp_path_for,
    validate_destination,
    write_lock,
)

ERR_NOTHING_TO_SAVE = "NOTHING_TO_SAVE"
ERR_SOURCE_CHANGED = "SOURCE_CHANGED"
ERR_SAME_AS_SOURCE = "SAME_AS_SOURCE"
ERR_DESTINATION_EXISTS = "DESTINATION_EXISTS"
ERR_DESTINATION_INVALID = "DESTINATION_INVALID"
ERR_FILE_LOCKED = "FILE_LOCKED"
ERR_SAVE_FAILED = "SAVE_FAILED"
ERR_OPEN_CHANGED = "OPEN_CHANGED_DURING_READ"
ERR_UNREADABLE_WORKBOOK = "UNREADABLE_WORKBOOK"

SOURCE_CHANGED_REASON = (
    "The file changed on disk after it was opened. Your changes were not saved. "
    "Use Save As to keep them in a new file, or reopen the workbook to review the external change."
)


class SessionOpenError(Exception):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass(slots=True)
class MasterSheetSession:
    """One open workbook: the document, the original package bytes, the fingerprint at open, and its editable layout."""

    path: Path
    document: MasterSheetDocument
    package: bytes
    baseline: SourceFingerprint
    expected: frozenset[CellAddress] = frozenset()


@dataclass(frozen=True, slots=True)
class SaveResult:
    ok: bool
    code: str = ""
    reason: str = ""
    destination: Path | None = None
    backup: Path | None = None
    saved_cells: int = 0
    cleanup_warning: str = ""


def open_session(path: Path) -> MasterSheetSession:
    """Read the workbook once into memory, verify the file did not change during the read, and open the document."""
    target = Path(path)
    try:
        stat = target.stat()
        data = target.read_bytes()
    except OSError as error:
        raise SessionOpenError("UNREADABLE_FILE", "The workbook could not be read.") from error
    try:
        snapshot = read_master_sheet(target)
    except MasterSheetReadError as error:
        raise SessionOpenError(ERR_UNREADABLE_WORKBOOK, str(error)) from error
    baseline = fingerprint_bytes(target, data, stat.st_mtime_ns)
    try:
        current = fingerprint_file(target)
    except OSError as error:
        raise SessionOpenError("UNREADABLE_FILE", "The workbook could not be read.") from error
    if not is_unchanged(baseline, current):
        raise SessionOpenError(ERR_OPEN_CHANGED, "The workbook changed while it was being opened. Open it again.")
    document = MasterSheetDocument.from_snapshot(snapshot)
    expected = frozenset(document.cells)
    return MasterSheetSession(path=target, document=document, package=data, baseline=baseline, expected=expected)


def _fail(code: str, reason: str, destination: Path | None = None) -> SaveResult:
    return SaveResult(ok=False, code=code, reason=reason, destination=destination)


def _source_unchanged(session: MasterSheetSession) -> bool:
    try:
        current = fingerprint_file(session.path)
    except OSError:
        return False
    return is_unchanged(session.baseline, current)


def _candidate(session: MasterSheetSession, destination: Path) -> Path:
    """Build and verify a patched copy in a temp file next to `destination`. Raises on any failure; removes temp."""
    temp = temp_path_for(destination)
    try:
        build_patched_package(session.package, temp, session.document)
        patched = [state.address for state in session.document.dirty_cells]
        verify_candidate(session.document, temp, patched)
    except BaseException:
        remove_quietly(temp)
        raise
    return temp


@dataclass(frozen=True, slots=True)
class _Adopted:
    """The file just written, re-read off the live session. Applied to the session only on the UI side."""

    path: Path
    package: bytes
    baseline: SourceFingerprint
    snapshot: WorkbookSnapshot
    saved_values: dict[CellAddress, tuple[Any, str]]


def _noop(*_args: object) -> None:
    return None


@dataclass(frozen=True, slots=True)
class SaveHooks:
    """Cooperative hooks for a background save. `checkpoint` may raise to cancel before the backup is created."""

    checkpoint: Callable[[], None] = _noop
    stage: Callable[[str], None] = _noop


@dataclass(frozen=True, slots=True)
class SaveOutcome:
    """Result of one save transaction. `adopted` is set only after a verified write; `saved` lists its cells."""

    result: SaveResult
    adopted: _Adopted | None = None
    saved: frozenset[CellAddress] = frozenset()


def snapshot_session(session: MasterSheetSession) -> MasterSheetSession:
    """Copy what a Save worker needs: dirty cell states only, so the UI-thread copy is O(dirty)."""
    document = session.document
    frozen = MasterSheetDocument(
        source_path=document.source_path,
        model=document.model,
        snapshot=document.snapshot,
        cells={address: replace(document.cells[address]) for address in document._dirty},
        warnings=document.warnings,
    )
    frozen._dirty.update(frozen.cells)
    return MasterSheetSession(
        path=session.path,
        document=frozen,
        package=session.package,
        baseline=session.baseline,
        expected=session.expected,
    )


def _read_adopted(path: Path, saved: frozenset[CellAddress], expected: frozenset[CellAddress]) -> _Adopted:
    """Re-read the written file in the worker, check its editable layout, and collect the saved cells' values."""
    snapshot = read_master_sheet(path)
    fresh: set[CellAddress] = set()
    saved_values: dict[CellAddress, tuple[Any, str]] = {}
    for row in snapshot.model.rows:
        for cell in row.cells:
            if not cell.editable:
                continue
            address = (cell.row, cell.column)
            fresh.add(address)
            if address in saved:
                saved_values[address] = (cell.raw_value, cell.display_value)
    if frozenset(fresh) != expected or len(saved_values) != len(saved):
        raise ValueError("The saved file's editable layout does not match the open document.")
    stat = path.stat()
    package = path.read_bytes()
    return _Adopted(path, package, fingerprint_bytes(path, package, stat.st_mtime_ns), snapshot, saved_values)


def apply_adopted(session: MasterSheetSession, adopted: _Adopted) -> None:
    """Make the verified file the session's baseline and update only the saved cells. UI thread only."""
    session.path = adopted.path
    session.package = adopted.package
    session.baseline = adopted.baseline
    session.document.source_path = adopted.path
    session.document.mark_saved(adopted.snapshot, adopted.saved_values)


def _delete_backup_file(path: Path) -> None:
    """Remove one backup file. Kept separate so tests can simulate a cleanup failure."""
    path.unlink()


def _cleanup_backup(backup: Path | None) -> str:
    """Delete the backup this Save created, never any other file. Returns a warning if it cannot be removed."""
    if backup is None:
        return ""
    try:
        _delete_backup_file(backup)
    except FileNotFoundError:
        return ""
    except OSError:
        return f"The temporary backup could not be removed and was kept at {backup}."
    return ""


class _PostWriteError(Exception):
    def __init__(self, path: Path, backup: Path | None) -> None:
        super().__init__("written but not re-read")
        self.path = path
        self.backup = backup


def _read_after_write(session: MasterSheetSession, path: Path, backup: Path | None) -> _Adopted:
    """Re-read the written file. A failure here means the file already changed, so it is reported as such."""
    saved = session.document.dirty_addresses
    try:
        return _read_adopted(path, saved, session.expected)
    except Exception as error:
        raise _PostWriteError(path, backup) from error


def _map_error(error: Exception, destination: Path) -> SaveResult:
    if isinstance(error, _PostWriteError):
        note = " A backup was kept at " + str(error.backup) + "." if error.backup else ""
        return _fail(
            ERR_SAVE_FAILED,
            "The file was written but could not be re-read to confirm it." + note,
            error.path,
        )
    if isinstance(error, (PackageWriteError, OutputVerificationError)):
        return _fail(error.code, error.reason, destination)
    if isinstance(error, OfficeFileLocked):
        return _fail(ERR_FILE_LOCKED, str(error), destination)
    if isinstance(error, OfficeSaveError):
        return _fail(ERR_SAVE_FAILED, str(error), destination)
    return _fail(ERR_SAVE_FAILED, "The file could not be saved; the original was kept.", destination)


def _checkpoint(hooks: SaveHooks, stage: str) -> None:
    hooks.stage(stage)
    hooks.checkpoint()


def _transact_save(session: MasterSheetSession, hooks: SaveHooks) -> SaveOutcome:
    """Save transaction on a snapshot. Touches only files; the live session is adopted later on the UI side."""
    source = session.path
    if not session.document.is_dirty:
        return SaveOutcome(_fail(ERR_NOTHING_TO_SAVE, "There are no changes to save.", source))
    saved_cells = len(session.document.dirty_cells)
    saved = session.document.dirty_addresses
    adopted: _Adopted | None = None
    backup: Path | None = None
    try:
        with write_lock(source):
            _checkpoint(hooks, "Writing MasterSheet...")
            if not _source_unchanged(session):
                return SaveOutcome(_fail(ERR_SOURCE_CHANGED, SOURCE_CHANGED_REASON, source))
            temp = _candidate(session, source)
            try:
                if not _source_unchanged(session):
                    return SaveOutcome(_fail(ERR_SOURCE_CHANGED, SOURCE_CHANGED_REASON, source))
                # Cancel is honoured only before the backup; once the replace starts the save runs to completion.
                backup = create_backup(source)
                if not _source_unchanged(session):
                    return SaveOutcome(_fail(ERR_SOURCE_CHANGED, SOURCE_CHANGED_REASON, source))
                replace_atomically(temp, source)
            finally:
                remove_quietly(temp)
            hooks.stage("Verifying workbook...")
            adopted = _read_after_write(session, source, backup)
            hooks.stage("Finalizing Save...")
    except OfficeOperationCancelled:
        return SaveOutcome(_fail("CANCELLED", "The save was cancelled. The original file was kept.", source))
    except Exception as error:  # noqa: BLE001 - every failure maps to a typed, user-safe result
        return SaveOutcome(_map_error(error, source))
    cleanup_warning = _cleanup_backup(backup)
    return SaveOutcome(
        SaveResult(
            ok=True,
            destination=source,
            backup=backup if cleanup_warning else None,
            saved_cells=saved_cells,
            cleanup_warning=cleanup_warning,
        ),
        adopted,
        saved,
    )


def _transact_save_as(
    session: MasterSheetSession,
    destination: Path,
    *,
    allow_overwrite: bool,
    hooks: SaveHooks,
) -> SaveOutcome:
    target = Path(destination)
    if path_key(target) == session.baseline.path:
        return SaveOutcome(_fail(ERR_SAME_AS_SOURCE, "Use Save to write the open file.", target))
    if target.is_dir():
        return SaveOutcome(_fail(ERR_DESTINATION_INVALID, "The destination is a folder.", target))
    try:
        validate_destination(
            target,
            allowed_suffixes=(session.path.suffix,),
            allow_overwrite=allow_overwrite,
        )
    except OfficeSaveError as error:
        code = ERR_DESTINATION_EXISTS if target.exists() else ERR_DESTINATION_INVALID
        return SaveOutcome(_fail(code, str(error), target))
    saved_cells = len(session.document.dirty_cells)
    saved = session.document.dirty_addresses
    adopted: _Adopted | None = None
    backup: Path | None = None
    try:
        with write_lock(target):
            _checkpoint(hooks, "Writing MasterSheet...")
            temp = _candidate(session, target)
            try:
                if target.exists():
                    backup = create_backup(target)
                replace_atomically(temp, target)
            finally:
                remove_quietly(temp)
            hooks.stage("Verifying workbook...")
            adopted = _read_after_write(session, target, backup)
            hooks.stage("Finalizing Save...")
    except OfficeOperationCancelled:
        return SaveOutcome(_fail("CANCELLED", "The save was cancelled. The original file was kept.", target))
    except Exception as error:  # noqa: BLE001 - every failure maps to a typed, user-safe result
        return SaveOutcome(_map_error(error, target))
    cleanup_warning = _cleanup_backup(backup)
    return SaveOutcome(
        SaveResult(
            ok=True,
            destination=target,
            backup=backup if cleanup_warning else None,
            saved_cells=saved_cells,
            cleanup_warning=cleanup_warning,
        ),
        adopted,
        saved,
    )


def run_save(snapshot: MasterSheetSession, hooks: SaveHooks = SaveHooks()) -> SaveOutcome:
    """Worker entry point for Save. Pass a `snapshot_session` copy; the live session is never mutated here."""
    return _transact_save(snapshot, hooks)


def run_save_as(
    snapshot: MasterSheetSession,
    destination: Path,
    *,
    allow_overwrite: bool = False,
    hooks: SaveHooks = SaveHooks(),
) -> SaveOutcome:
    """Worker entry point for Save As. Pass a `snapshot_session` copy; the live session is never mutated here."""
    return _transact_save_as(snapshot, destination, allow_overwrite=allow_overwrite, hooks=hooks)


def commit(session: MasterSheetSession, outcome: SaveOutcome) -> SaveResult:
    """Apply a worker's outcome to the live session. Call on the UI thread only."""
    if outcome.adopted is not None:
        apply_adopted(session, outcome.adopted)
    return outcome.result


def save(session: MasterSheetSession) -> SaveResult:
    """Write the open document back to its source file, guarded by the fingerprint taken at open."""
    return commit(session, _transact_save(session, SaveHooks()))


def save_as(session: MasterSheetSession, destination: Path, *, allow_overwrite: bool = False) -> SaveResult:
    """Write a new copy built from the in-memory original. Never touches the source. Ignores source changes."""
    return commit(session, _transact_save_as(session, destination, allow_overwrite=allow_overwrite, hooks=SaveHooks()))
