"""MasterSheet test isolation: write-capable tests touch only tmp_path copies, never repository samples or templates."""

from __future__ import annotations

from pathlib import Path

from app.core.mastersheet import save_service as S
from app.core.mastersheet.reader import read_master_sheet
from tests.mastersheet_isolation import (
    MASTERSHEET_SAMPLES,
    REPO_TEMPLATES,
    file_sha256,
    is_protected_destination,
)

SIX_SAY = "Honda_6SAY_Container_MasterSheet_r01.xlsx"
SIX_TWO_XS = "Honda_62XS_Container_MasterSheet_r02.xlsx"
TEMPLATE = "Honda_xxxx_Container_MasterSheet_r02.xlsx"
NEW_VALUE = "ISOLATION-TEST"


def _edit_project(session: S.MasterSheetSession) -> tuple[int, int]:
    document = session.document
    address = next(k for k, s in document.cells.items() if s.column_key.endswith("|project name"))
    result = document.edit(address[0], address[1], NEW_VALUE)
    assert result.ok and result.changed
    return address


def _raw_at(path: Path, address: tuple[int, int]):
    snapshot = read_master_sheet(path)
    return next(c.raw_value for row in snapshot.model.rows for c in row.cells if (c.row, c.column) == address)


def test_repository_folders_are_protected_and_tmp_paths_are_not(tmp_path: Path) -> None:
    assert is_protected_destination(MASTERSHEET_SAMPLES / SIX_SAY)
    assert is_protected_destination(REPO_TEMPLATES / TEMPLATE)
    assert is_protected_destination(MASTERSHEET_SAMPLES / ".." / "MasterSheet" / SIX_SAY)
    assert not is_protected_destination(tmp_path / SIX_SAY)


def test_save_writes_only_the_temp_copy_and_backup_stays_under_tmp_path(writable_mastersheet_copy, tmp_path: Path):
    source = writable_mastersheet_copy(SIX_SAY)
    before_sample = file_sha256(MASTERSHEET_SAMPLES / SIX_SAY)
    session = S.open_session(source)
    address = _edit_project(session)

    result = S.save(session)

    assert result.ok, result.reason
    assert result.destination == source
    assert result.backup is None
    assert not list(tmp_path.glob(f"{source.stem}.backup_*")), "the temporary backup is removed after a verified Save"
    assert _raw_at(source, address) == NEW_VALUE
    assert file_sha256(MASTERSHEET_SAMPLES / SIX_SAY) == before_sample


def test_save_as_writes_only_temp_paths(writable_mastersheet_copy, tmp_path: Path):
    source = writable_mastersheet_copy(SIX_SAY)
    before_sample = file_sha256(MASTERSHEET_SAMPLES / SIX_SAY)
    session = S.open_session(source)
    address = _edit_project(session)
    destination = tmp_path / "saved_as.xlsx"

    result = S.save_as(session, destination)

    assert result.ok, result.reason
    assert _raw_at(destination, address) == NEW_VALUE
    assert file_sha256(MASTERSHEET_SAMPLES / SIX_SAY) == before_sample
    assert session.path == destination


def test_round_trip_on_temp_copy_leaves_repository_sample_untouched(writable_mastersheet_copy, tmp_path: Path):
    source = writable_mastersheet_copy(SIX_TWO_XS)
    before_sample = file_sha256(MASTERSHEET_SAMPLES / SIX_TWO_XS)
    session = S.open_session(source)
    address = _edit_project(session)

    assert S.save(session).ok
    reopened = S.open_session(source)

    assert _raw_at(source, address) == NEW_VALUE
    assert reopened.document.is_dirty is False
    assert file_sha256(MASTERSHEET_SAMPLES / SIX_TWO_XS) == before_sample


def test_external_change_simulation_modifies_only_the_temp_copy(writable_mastersheet_copy, tmp_path: Path):
    source = writable_mastersheet_copy(SIX_SAY)
    before_sample = file_sha256(MASTERSHEET_SAMPLES / SIX_SAY)
    session = S.open_session(source)
    _edit_project(session)
    other = writable_mastersheet_copy(SIX_TWO_XS)
    source.write_bytes(other.read_bytes())

    result = S.save(session)

    assert result.ok is False and result.code == S.ERR_SOURCE_CHANGED
    assert file_sha256(MASTERSHEET_SAMPLES / SIX_SAY) == before_sample


def test_template_copy_is_writable_only_under_tmp_path(writable_mastersheet_template_copy, tmp_path: Path):
    copied = writable_mastersheet_template_copy(TEMPLATE)
    before_template = file_sha256(REPO_TEMPLATES / TEMPLATE)

    session = S.open_session(copied)
    result = S.save(session)

    assert result.code == S.ERR_NOTHING_TO_SAVE
    assert copied.parent == tmp_path
    assert file_sha256(REPO_TEMPLATES / TEMPLATE) == before_template


def test_mastersheet_sample_path_fixture_resolves_inside_the_repository(mastersheet_sample_path) -> None:
    path = mastersheet_sample_path(SIX_SAY)
    assert is_protected_destination(path)
    assert path.name == SIX_SAY
