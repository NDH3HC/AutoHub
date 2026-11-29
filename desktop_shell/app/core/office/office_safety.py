"""Office-generic save safety: per-path write locks, timestamped backups, and atomic replacement.

The original destination is never removed before a verified temporary file replaces it. Handlers map the
shared Office errors to their own typed errors at their boundary.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from app.core.office.office_errors import OfficeFileLocked, OfficeSaveError

_locks_guard = threading.Lock()
_path_locks: dict[str, threading.Lock] = {}


def _lock_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


@contextmanager
def write_lock(path: Path) -> Iterator[None]:
    """Serialize writes to one file within this process. Other paths are unaffected."""
    key = _lock_key(path)
    with _locks_guard:
        lock = _path_locks.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        raise OfficeFileLocked("Another AutoHub operation is already writing this file.")
    try:
        yield
    finally:
        lock.release()


def create_backup(source: Path, backup_dir: Path | None = None) -> Path:
    """Copy source to a timestamped sibling. The original is never moved or deleted."""
    if not source.exists():
        raise OfficeSaveError("Nothing to back up; the source file does not exist.")
    directory = backup_dir or source.parent
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    target = directory / f"{source.stem}.backup_{stamp}{source.suffix}"
    try:
        shutil.copy2(source, target)
    except OSError as error:
        raise OfficeSaveError("Backup could not be created.") from error
    return target


def validate_destination(destination: Path, *, allowed_suffixes: Iterable[str], allow_overwrite: bool) -> None:
    if destination.suffix.lower() not in {suffix.lower() for suffix in allowed_suffixes}:
        raise OfficeSaveError("Destination file type is not supported for this operation.")
    if destination.exists() and not allow_overwrite:
        raise OfficeSaveError("Destination already exists and overwrite is not allowed.")
    if not destination.parent.exists():
        raise OfficeSaveError("Destination folder does not exist.")


def temp_path_for(destination: Path) -> Path:
    """A unique temporary file in the destination folder, so os.replace stays on one volume."""
    descriptor, name = tempfile.mkstemp(
        prefix=f".{destination.stem}.",
        suffix=f".tmp{destination.suffix}",
        dir=str(destination.parent),
    )
    os.close(descriptor)
    return Path(name)


def replace_atomically(temp: Path, destination: Path) -> None:
    """Swap the verified temp file into place; the original stays intact if this raises."""
    try:
        os.replace(temp, destination)
    except PermissionError as error:
        raise OfficeFileLocked("Destination is locked by another program; the original file was kept.") from error
    except OSError as error:
        raise OfficeSaveError("Destination could not be replaced; the original file was kept.") from error


def remove_quietly(temp: Path | None) -> None:
    """Delete only the temp file this module created; callers must never pass user paths."""
    if temp is None:
        return
    try:
        temp.unlink(missing_ok=True)
    except OSError:
        pass
