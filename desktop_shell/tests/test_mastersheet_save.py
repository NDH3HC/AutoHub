"""MasterSheet save service: guarded Save, Save As, external-change protection and mark_saved on success only."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from app.core.mastersheet import save_service as S
from app.core.mastersheet.output_verifier import OutputVerificationError
from app.core.mastersheet.reader import read_master_sheet
from app.core.office.office_errors import OfficeFileLocked
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS

NEW_VALUE = "SAVE-SERVICE-TEST"


def _copy(source: Path, target: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    shutil.copyfile(source, target)
    return target


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _open(tmp_path: Path, source: Path = SIX_SAY, name: str = "ms.xlsx") -> S.MasterSheetSession:
    return S.open_session(_copy(source, tmp_path / name))


def _edit_project(session: S.MasterSheetSession) -> tuple[int, int]:
    document = session.document
    address = next(k for k, s in document.cells.items() if s.column_key.endswith("|project name"))
    result = document.edit(address[0], address[1], NEW_VALUE)
    assert result.ok and result.changed
    return address


def _raw_at(path: Path, address: tuple[int, int]):
    snapshot = read_master_sheet(path)
    return next(c.raw_value for row in snapshot.model.rows for c in row.cells if (c.row, c.column) == address)


# --- open --------------------------------------------------------------------------

def test_open_session_records_fingerprint_and_clean_document(tmp_path: Path) -> None:
    session = _open(tmp_path)
    assert session.document.is_dirty is False
    assert session.baseline.size == len(session.package)
    assert session.path == tmp_path / "ms.xlsx"


def test_open_of_a_non_workbook_raises_a_typed_user_error_and_keeps_the_file(tmp_path: Path) -> None:
    bogus = tmp_path / "bogus.xlsx"
    bogus.write_bytes(b"plain text")
    before = _sha(bogus)

    with pytest.raises(S.SessionOpenError) as info:
        S.open_session(bogus)

    assert info.value.code == S.ERR_UNREADABLE_WORKBOOK
    assert "could not be read" in info.value.reason
    assert _sha(bogus) == before


def test_failed_open_keeps_the_previously_open_session(tmp_path: Path) -> None:
    current = _open(tmp_path)
    bogus = tmp_path / "bogus.xlsx"
    bogus.write_bytes(b"plain text")

    with pytest.raises(S.SessionOpenError):
        S.open_session(bogus)

    assert current.path == tmp_path / "ms.xlsx"
    assert current.document.is_dirty is False


# --- Save ----------------------------------------------------------------------------

def test_save_nothing_to_save_is_refused_and_source_untouched(tmp_path: Path) -> None:
    session = _open(tmp_path)
    before = _sha(session.path)

    result = S.save(session)

    assert result.ok is False and result.code == S.ERR_NOTHING_TO_SAVE
    assert _sha(session.path) == before


def test_save_writes_source_removes_its_backup_and_marks_document_saved(tmp_path: Path) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)
    original_hash = _sha(session.path)

    result = S.save(session)

    assert result.ok, result.reason
    assert result.saved_cells == 1
    assert result.backup is None and result.cleanup_warning == ""
    assert not list(tmp_path.glob("ms.backup_*")), "the temporary backup is removed after a verified Save"
    assert _sha(session.path) != original_hash
    assert _raw_at(session.path, address) == NEW_VALUE
    assert session.document.is_dirty is False
    assert session.document.cells[address].current_value == NEW_VALUE
    assert session.baseline.sha256 == hashlib.sha256(session.path.read_bytes()).hexdigest()


def test_save_blocks_when_source_changed_externally_and_keeps_external_bytes(tmp_path: Path) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    external = _copy(SIX_TWO_XS, tmp_path / "external.xlsx").read_bytes()
    session.path.write_bytes(external)

    result = S.save(session)

    assert result.ok is False and result.code == S.ERR_SOURCE_CHANGED
    assert session.path.read_bytes() == external, "the external change must not be overwritten"
    assert session.document.is_dirty is True, "a refused save must not mark the document saved"


def test_failed_verification_does_not_replace_source_or_mark_saved(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    before = _sha(session.path)

    def reject(*args, **kwargs):
        raise OutputVerificationError("VERIFY_MISMATCH", "forced mismatch")

    monkeypatch.setattr(S, "verify_candidate", reject)
    result = S.save(session)

    assert result.ok is False and result.code == "VERIFY_MISMATCH"
    assert _sha(session.path) == before
    assert session.document.is_dirty is True


def test_locked_destination_keeps_original_and_document_dirty(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    before = _sha(session.path)

    def locked(temp, destination):
        raise OfficeFileLocked("Destination is locked by another program; the original file was kept.")

    monkeypatch.setattr(S, "replace_atomically", locked)
    result = S.save(session)

    assert result.ok is False and result.code == S.ERR_FILE_LOCKED
    assert _sha(session.path) == before
    assert session.document.is_dirty is True
    assert not list(tmp_path.glob(".ms.*.tmp.xlsx")), "the temp candidate must be removed"


# --- Save As -------------------------------------------------------------------------

def test_save_as_to_new_file_leaves_source_untouched_and_follows_new_file(tmp_path: Path) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)
    source_hash = _sha(session.path)
    destination = tmp_path / "copy.xlsx"

    result = S.save_as(session, destination)

    assert result.ok, result.reason
    assert _sha(tmp_path / "ms.xlsx") == source_hash
    assert _raw_at(destination, address) == NEW_VALUE
    assert session.path == destination
    assert session.document.source_path == destination
    assert session.document.is_dirty is False


def test_save_as_works_when_source_changed_externally(tmp_path: Path) -> None:
    session = _open(tmp_path)
    address = _edit_project(session)
    external = _copy(SIX_TWO_XS, tmp_path / "external.xlsx").read_bytes()
    session.path.write_bytes(external)
    destination = tmp_path / "separate.xlsx"

    result = S.save_as(session, destination)

    assert result.ok, result.reason
    assert (tmp_path / "ms.xlsx").read_bytes() == external, "Save As must not write the changed source"
    assert _raw_at(destination, address) == NEW_VALUE


def test_save_as_same_path_is_refused(tmp_path: Path) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    result = S.save_as(session, session.path)
    assert result.ok is False and result.code == S.ERR_SAME_AS_SOURCE


def test_save_as_existing_destination_needs_overwrite_confirmation(tmp_path: Path) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    existing = _copy(SIX_TWO_XS, tmp_path / "existing.xlsx")
    before = _sha(existing)

    refused = S.save_as(session, existing)

    assert refused.ok is False and refused.code == S.ERR_DESTINATION_EXISTS
    assert _sha(existing) == before

    accepted = S.save_as(session, existing, allow_overwrite=True)

    assert accepted.ok, accepted.reason
    assert accepted.backup is None
    assert not list(tmp_path.glob("existing.backup_*")), "the temporary backup is removed after a verified overwrite"


def test_save_as_folder_destination_is_refused(tmp_path: Path) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    folder = tmp_path / "subfolder.xlsx"
    folder.mkdir()
    result = S.save_as(session, folder, allow_overwrite=True)
    assert result.ok is False and result.code == S.ERR_DESTINATION_INVALID


def test_save_as_wrong_suffix_is_refused(tmp_path: Path) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    result = S.save_as(session, tmp_path / "copy.txt")
    assert result.ok is False and result.code == S.ERR_DESTINATION_INVALID


def test_save_as_missing_folder_is_refused(tmp_path: Path) -> None:
    session = _open(tmp_path)
    _edit_project(session)
    result = S.save_as(session, tmp_path / "missing" / "copy.xlsx")
    assert result.ok is False and result.code == S.ERR_DESTINATION_INVALID


def test_save_as_failure_keeps_document_dirty(tmp_path: Path, monkeypatch) -> None:
    session = _open(tmp_path)
    _edit_project(session)

    def reject(*args, **kwargs):
        raise OutputVerificationError("VERIFY_MISMATCH", "forced mismatch")

    monkeypatch.setattr(S, "verify_candidate", reject)
    result = S.save_as(session, tmp_path / "copy.xlsx")

    assert result.ok is False
    assert session.document.is_dirty is True
    assert not (tmp_path / "copy.xlsx").exists()
