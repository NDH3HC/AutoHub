"""Package writer: patched copies differ only in the expected parts; the source is never modified."""

from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import pytest

from app.core.mastersheet.document import MasterSheetDocument
from app.core.mastersheet.package_writer import (
    ERR_PACKAGE_INVALID,
    PackageWriteError,
    build_patched_package,
    compare_packages,
)
from app.core.mastersheet.reader import read_master_sheet
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS


def _copy(source: Path, tmp_path: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    return target


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _edited_document(source: Path, tmp_path: Path) -> tuple[MasterSheetDocument, Path]:
    copied = _copy(source, tmp_path)
    document = MasterSheetDocument.from_snapshot(read_master_sheet(copied))
    address = next(k for k, s in document.cells.items() if s.column_key.endswith("|project name"))
    result = document.edit(address[0], address[1], "PKG-WRITER-TEST")
    assert result.ok and result.changed
    return document, copied


@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS], ids=["6SAY", "62XS"])
def test_patched_package_changes_only_expected_parts(tmp_path: Path, source: Path) -> None:
    document, copied = _edited_document(source, tmp_path)
    before = _sha(copied)
    output = tmp_path / "patched.xlsx"

    build = build_patched_package(copied.read_bytes(), output, document)

    assert output.exists()
    assert build.comparison.verified
    assert build.comparison.unexpected_changed == ()
    assert build.comparison.added == () and build.comparison.removed == ()
    assert build.worksheet_part in build.comparison.expected_changed
    assert len(build.patched_coordinates) >= 1
    assert _sha(copied) == before, "the source file must never be written"


def test_patched_copy_is_readable_by_the_reader(tmp_path: Path) -> None:
    document, copied = _edited_document(SIX_SAY, tmp_path)
    output = tmp_path / "patched.xlsx"
    build_patched_package(copied.read_bytes(), output, document)

    reread = read_master_sheet(output)

    assert reread.model.sheet_name == document.model.sheet_name


def test_non_package_bytes_are_refused(tmp_path: Path) -> None:
    document, _ = _edited_document(SIX_SAY, tmp_path)
    with pytest.raises(PackageWriteError) as caught:
        build_patched_package(b"not a zip archive", tmp_path / "out.xlsx", document)
    assert caught.value.code == "UNREADABLE_PACKAGE"


def test_compare_packages_flags_unexpected_changes() -> None:
    before = {"a.xml": b"1", "b.xml": b"2", "c.xml": b"3"}
    after = {"a.xml": b"X", "b.xml": b"2", "c.xml": b"Y", "d.xml": b"new"}

    comparison = compare_packages(before, after, expected={"a.xml"})

    assert comparison.actual_changed == ("a.xml", "c.xml")
    assert comparison.unexpected_changed == ("c.xml",)
    assert comparison.added == ("d.xml",)
    assert comparison.verified is False


def test_compare_packages_accepts_only_expected_changes() -> None:
    before = {"a.xml": b"1", "b.xml": b"2"}
    after = {"a.xml": b"X", "b.xml": b"2"}

    comparison = compare_packages(before, after, expected={"a.xml"})

    assert comparison.verified is True
    assert comparison.unchanged == ("b.xml",)


def test_compare_packages_treats_removed_parts_as_failure() -> None:
    comparison = compare_packages({"a.xml": b"1", "b.xml": b"2"}, {"a.xml": b"1"}, expected=set())
    assert comparison.removed == ("b.xml",)
    assert comparison.verified is False


def test_package_is_zip_without_duplicate_names(tmp_path: Path) -> None:
    document, copied = _edited_document(SIX_SAY, tmp_path)
    output = tmp_path / "patched.xlsx"
    build_patched_package(copied.read_bytes(), output, document)
    with zipfile.ZipFile(io.BytesIO(output.read_bytes())) as archive:
        names = archive.namelist()
    assert len(names) == len(set(names))
