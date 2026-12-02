"""MasterSheet backup lifecycle: the Save backup is transaction safety only, removed after a verified success.

Every workbook is a copy under tmp_path. Repository samples and templates are never written.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from app.core.mastersheet import save_service as S
from app.core.mastersheet.reader import read_master_sheet
from app.core.office.office_errors import OfficeFileLocked
from tests.mastersheet_isolation import MASTERSHEET_SAMPLES, file_sha256
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS

NEW_VALUE = "BACKUP-LIFECYCLE"
UNRELATED_NAME = "ms.backup_20200101_000000_000000.xlsx"


def _copy(source: Path, target: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    shutil.copyfile(source, target)
    return target


def _open(tmp_path: Path, name: str = "ms.xlsx") -> S.MasterSheetSession:
    return S.open_session(_copy(SIX_SAY, tmp_path / name))


def _edit_project(session: S.MasterSheetSession) -> tuple[int, int]:
    document = session.document
    address = next(k for k, s in document.cells.items() if s.column_key.endswith("|project name"))
    result = document.edit(address[0], address[1], NEW_VALUE)
    assert result.ok and result.changed
    return address


def _raw_at(path: Path, address: tuple[int, int]):
    snapshot = read_master_sheet(path)
    return next(c.raw_value for row in snapshot.model.rows for c in row.cells if (c.row, c.column) == address)


def _backups(folder: Path, stem: str) -> list[Path]:
    return sorted(folder.glob(f"{stem}.backup_*"))


def _seed_unrelated_backup(folder: Path) -> Path:
    unrelated = folder / UNRELATED_NAME
    unrelated.write_bytes(b"unrelated older backup")
    return unrelated


def _fail_backup_delete(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(path: Path) -> None:
        raise PermissionError(f"refused for test: {path.name}")

    monkeypatch.setattr(S, "_delete_backup_file", refuse)


# 1. Successful Save removes its backup.

def test_successful_save_removes_its_backup(tmp_path: Path) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)

    result = S.save(session)

    assert result.ok, result.reason
    assert result.backup is None and result.cleanup_warning == ""
    assert _backups(tmp_path, "ms") == []
    assert _raw_at(session.path, address) == NEW_VALUE


# 2. Failed Save keeps the backup for recovery.

def test_failed_save_after_backup_keeps_backup(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    before = file_sha256(session.path)

    def locked(temp, destination):
        raise OfficeFileLocked("Destination is locked by another program; the original file was kept.")

    monkeypatch.setattr(S, "replace_atomically", locked)
    result = S.save(session)

    assert result.ok is False and result.code == S.ERR_FILE_LOCKED
    assert file_sha256(session.path) == before
    backups = _backups(tmp_path, "ms")
    assert len(backups) == 1, "a failed Save must keep the backup it created"
    assert file_sha256(backups[0]) == before, "the kept backup holds the pre-save bytes"


def test_verification_failure_creates_no_backup_to_keep(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    _edit_project(session)

    def reject(*args, **kwargs):
        raise S.OutputVerificationError("VERIFY_MISMATCH", "forced mismatch")

    monkeypatch.setattr(S, "verify_candidate", reject)
    result = S.save(session)

    assert result.ok is False and result.code == "VERIFY_MISMATCH"
    assert _backups(tmp_path, "ms") == []


# 3. Backup cleanup failure after a successful Save: Save succeeds with a warning and no rollback.

def test_backup_cleanup_failure_keeps_save_successful_with_warning(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)
    _fail_backup_delete(monkeypatch)

    result = S.save(session)

    assert result.ok, result.reason
    assert result.code == ""
    assert "could not be removed" in result.cleanup_warning
    assert result.backup is not None and result.backup.exists()
    assert _raw_at(session.path, address) == NEW_VALUE, "the saved workbook is not rolled back"
    assert session.document.is_dirty is False
    assert session.baseline.sha256 == hashlib.sha256(session.path.read_bytes()).hexdigest()


def test_cleanup_warning_is_shown_in_the_page_status_without_blocking(tmp_path: Path) -> None:
    pytest.importorskip("PySide6")
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from app.mastersheet.pages import MasterSheetPage
    from app.mastersheet.view_model import MasterSheetViewModel

    QApplication.instance() or QApplication([])
    page = MasterSheetPage(MasterSheetViewModel())
    page._report_save(
        S.SaveResult(
            ok=True,
            destination=tmp_path / "ms.xlsx",
            backup=tmp_path / "ms.backup_x.xlsx",
            saved_cells=1,
            cleanup_warning="The temporary backup could not be removed and was kept at x.",
        )
    )

    assert page._status.text().startswith("Saved 1 cell(s) to ms.xlsx.")
    assert "could not be removed" in page._status.text()


# 4. Unrelated backups are never touched.

def test_unrelated_backups_remain_untouched(tmp_path: Path) -> None:
    unrelated = _seed_unrelated_backup(tmp_path)
    before = file_sha256(unrelated)
    session = _open(tmp_path)
    _edit_project(session)

    result = S.save(session)

    assert result.ok, result.reason
    assert unrelated.exists() and file_sha256(unrelated) == before
    assert _backups(tmp_path, "ms") == [unrelated], "only the unrelated backup remains"


def test_unrelated_backups_survive_a_cleanup_failure_too(tmp_path: Path, monkeypatch) -> None:
    unrelated = _seed_unrelated_backup(tmp_path)
    session = _open(tmp_path)
    _edit_project(session)
    _fail_backup_delete(monkeypatch)

    result = S.save(session)

    assert result.ok and result.cleanup_warning
    assert unrelated.exists()


def test_cleanup_removes_only_the_backup_path_it_created(tmp_path: Path, monkeypatch) -> None:
    unrelated = _seed_unrelated_backup(tmp_path)
    session = _open(tmp_path)
    _edit_project(session)
    deleted: list[str] = []
    real_delete = S._delete_backup_file

    def record(path: Path) -> None:
        deleted.append(path.name)
        real_delete(path)

    monkeypatch.setattr(S, "_delete_backup_file", record)
    result = S.save(session)

    assert result.ok, result.reason
    assert len(deleted) == 1 and deleted[0].startswith("ms.backup_")
    assert deleted[0] != UNRELATED_NAME
    assert unrelated.exists()


# 5. Save As to a new file creates no backup.

def test_save_as_new_file_creates_no_backup(tmp_path: Path) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)
    destination = tmp_path / "fresh.xlsx"

    result = S.save_as(session, destination)

    assert result.ok, result.reason
    assert result.backup is None
    assert _raw_at(destination, address) == NEW_VALUE
    assert not list(tmp_path.glob("fresh.backup_*"))


# 6. Save As overwrite: temporary backup removed after success, kept after failure.

def test_save_as_overwrite_removes_temporary_backup_after_success(tmp_path: Path) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)
    existing = _copy(SIX_TWO_XS, tmp_path / "existing.xlsx")

    result = S.save_as(session, existing, allow_overwrite=True)

    assert result.ok, result.reason
    assert result.backup is None
    assert not list(tmp_path.glob("existing.backup_*"))
    assert _raw_at(existing, address) == NEW_VALUE


def test_save_as_overwrite_keeps_backup_after_failure(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    existing = _copy(SIX_TWO_XS, tmp_path / "existing.xlsx")
    before = file_sha256(existing)

    def locked(temp, destination):
        raise OfficeFileLocked("Destination is locked by another program; the original file was kept.")

    monkeypatch.setattr(S, "replace_atomically", locked)
    result = S.save_as(session, existing, allow_overwrite=True)

    assert result.ok is False and result.code == S.ERR_FILE_LOCKED
    assert file_sha256(existing) == before
    backups = _backups(tmp_path, "existing")
    assert len(backups) == 1 and file_sha256(backups[0]) == before


def test_save_as_overwrite_cleanup_failure_is_a_warning(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)
    existing = _copy(SIX_TWO_XS, tmp_path / "existing.xlsx")
    _fail_backup_delete(monkeypatch)

    result = S.save_as(session, existing, allow_overwrite=True)

    assert result.ok, result.reason
    assert result.cleanup_warning
    assert _raw_at(existing, address) == NEW_VALUE
    assert result.backup is not None and result.backup.exists()


# 7. Repository samples and templates remain unchanged.

def test_repository_samples_are_unchanged_by_backup_lifecycle(tmp_path: Path, monkeypatch) -> None:
    sample_before = file_sha256(MASTERSHEET_SAMPLES / SIX_SAY.name)
    session = _open(tmp_path)
    _edit_project(session)
    assert S.save(session).ok
    session2 = _open(tmp_path, name="again.xlsx")
    _edit_project(session2)
    _fail_backup_delete(monkeypatch)
    assert S.save(session2).cleanup_warning

    assert file_sha256(MASTERSHEET_SAMPLES / SIX_SAY.name) == sample_before
