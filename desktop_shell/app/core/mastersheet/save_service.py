"""MasterSheet save service: guarded Save in place, and Save As from the in-memory original. No Qt, no UI logic.

Save writes the source only when all of these hold: the document is dirty, the file on disk still matches the
fingerprint taken at open, the candidate package verifies part by part and cell by cell, and a backup exists. The
candidate replaces the source atomically. The document is marked saved only after the written file is re-read.

Save As builds from the in-memory original bytes, so it works even when the source changed on disk. It never
writes the source. After a successful Save As the session follows the new file.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.mastersheet.document import MasterSheetDocument
from app.core.mastersheet.output_verifier import OutputVerificationError, verify_candidate
from app.core.mastersheet.package_writer import PackageWriteError, build_patched_package
from app.core.mastersheet.reader import read_master_sheet
from app.core.mastersheet.source_guard import (
    SourceFingerprint,
    fingerprint_bytes,
    fingerprint_file,
    is_unchanged,
    path_key,
)
from app.core.office.office_errors import OfficeFileLocked, OfficeSaveError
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
    """One open workbook: the document, the original package bytes and the fingerprint taken at open."""

    path: Path
    document: MasterSheetDocument
    package: bytes
    baseline: SourceFingerprint


@dataclass(frozen=True, slots=True)
class SaveResult:
    ok: bool
    code: str = ""
    reason: str = ""
    destination: Path | None = None
    backup: Path | None = None
    saved_cells: int = 0


def open_session(path: Path) -> MasterSheetSession:
    """Read the workbook once into memory, verify the file did not change during the read, and open the document."""
    target = Path(path)
    try:
        stat = target.stat()
        data = target.read_bytes()
    except OSError as error:
        raise SessionOpenError("UNREADABLE_FILE", "The workbook could not be read.") from error
    snapshot = read_master_sheet(target)
    baseline = fingerprint_bytes(target, data, stat.st_mtime_ns)
    try:
        current = fingerprint_file(target)
    except OSError as error:
        raise SessionOpenError("UNREADABLE_FILE", "The workbook could not be read.") from error
    if not is_unchanged(baseline, current):
        raise SessionOpenError(ERR_OPEN_CHANGED, "The workbook changed while it was being opened. Open it again.")
    document = MasterSheetDocument.from_snapshot(snapshot)
    return MasterSheetSession(path=target, document=document, package=data, baseline=baseline)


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


def _adopt(session: MasterSheetSession, path: Path) -> None:
    """Re-read the file now on disk, make it the session's baseline and mark the document saved."""
    snapshot = read_master_sheet(path)
    stat = path.stat()
    package = path.read_bytes()
    session.path = path
    session.package = package
    session.baseline = fingerprint_bytes(path, package, stat.st_mtime_ns)
    session.document.source_path = path
    session.document.mark_saved(snapshot)


class _PostWriteError(Exception):
    def __init__(self, path: Path, backup: Path | None) -> None:
        super().__init__("written but not re-read")
        self.path = path
        self.backup = backup


def _adopt_after_write(session: MasterSheetSession, path: Path, backup: Path | None) -> None:
    """Adopt the written file. A failure here means the file already changed, so it is reported as such."""
    try:
        _adopt(session, path)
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


def save(session: MasterSheetSession) -> SaveResult:
    """Write the open document back to its source file, guarded by the fingerprint taken at open."""
    source = session.path
    if not session.document.is_dirty:
        return _fail(ERR_NOTHING_TO_SAVE, "There are no changes to save.", source)
    saved_cells = len(session.document.dirty_cells)
    try:
        with write_lock(source):
            if not _source_unchanged(session):
                return _fail(ERR_SOURCE_CHANGED, SOURCE_CHANGED_REASON, source)
            temp = _candidate(session, source)
            backup: Path | None = None
            try:
                if not _source_unchanged(session):
                    return _fail(ERR_SOURCE_CHANGED, SOURCE_CHANGED_REASON, source)
                backup = create_backup(source)
                if not _source_unchanged(session):
                    return _fail(ERR_SOURCE_CHANGED, SOURCE_CHANGED_REASON, source)
                replace_atomically(temp, source)
            finally:
                remove_quietly(temp)
            _adopt_after_write(session, source, backup)
    except Exception as error:  # noqa: BLE001 - every failure maps to a typed, user-safe result
        return _map_error(error, source)
    return SaveResult(ok=True, destination=source, backup=backup, saved_cells=saved_cells)


def save_as(session: MasterSheetSession, destination: Path, *, allow_overwrite: bool = False) -> SaveResult:
    """Write a new copy built from the in-memory original. Never touches the source. Ignores source changes."""
    target = Path(destination)
    if path_key(target) == session.baseline.path:
        return _fail(ERR_SAME_AS_SOURCE, "Use Save to write the open file.", target)
    if target.is_dir():
        return _fail(ERR_DESTINATION_INVALID, "The destination is a folder.", target)
    try:
        validate_destination(
            target,
            allowed_suffixes=(session.path.suffix,),
            allow_overwrite=allow_overwrite,
        )
    except OfficeSaveError as error:
        code = ERR_DESTINATION_EXISTS if target.exists() else ERR_DESTINATION_INVALID
        return _fail(code, str(error), target)
    saved_cells = len(session.document.dirty_cells)
    try:
        with write_lock(target):
            temp = _candidate(session, target)
            backup: Path | None = None
            try:
                if target.exists():
                    backup = create_backup(target)
                replace_atomically(temp, target)
            finally:
                remove_quietly(temp)
            _adopt_after_write(session, target, backup)
    except Exception as error:  # noqa: BLE001 - every failure maps to a typed, user-safe result
        return _map_error(error, target)
    return SaveResult(ok=True, destination=target, backup=backup, saved_cells=saved_cells)
