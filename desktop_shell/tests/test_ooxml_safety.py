"""XML and package safety: DTD and entity refusal, size and entry limits, compression ratio, and normal workbooks.

Synthetic packages are written only to pytest's tmp_path. Real workbooks are copied before use.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest

from app.core.excel import ooxml_safety as S
from app.core.excel.ooxml_package import OoxmlPackageError, resolve_worksheet
from tests.test_ooxml_relationships import _package, _rels_xml, _workbook_xml, _WS
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS, TEMPLATE


def _copy(source: Path, tmp_path: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    return target


def _valid_package(path: Path, workbook: str | None = None) -> Path:
    return _package(
        path,
        workbook if workbook is not None else _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "worksheets/sheet1.xml", None)]),
        ["xl/worksheets/sheet1.xml"],
    )


# --- DTD and entity refusal -------------------------------------------------------------

@pytest.mark.parametrize(
    "declaration",
    [
        '<!DOCTYPE workbook [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>',
        '<!DOCTYPE workbook SYSTEM "http://example.invalid/evil.dtd">',
        '<!ENTITY expand "xxxxxxxx">',
        '<!ELEMENT workbook ANY>',
        '<!ATTLIST sheet name CDATA #IMPLIED>',
    ],
    ids=["internal-entity-file", "external-dtd", "entity-only", "element", "attlist"],
)
def test_dtd_and_entity_declarations_are_refused(tmp_path: Path, declaration: str) -> None:
    workbook = f'<?xml version="1.0"?>{declaration}<workbook xmlns="x"><sheets/></workbook>'
    path = _valid_package(tmp_path / "p.xlsx", workbook=workbook)
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "DTD_FORBIDDEN"


def test_dtd_check_refuses_declarations_in_relationships_too(tmp_path: Path) -> None:
    rels = '<?xml version="1.0"?><!DOCTYPE Relationships [<!ENTITY a "b">]><Relationships/>'
    path = tmp_path / "p.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", _workbook_xml([("Master sheet", "1", "rId1")]))
        z.writestr("xl/_rels/workbook.xml.rels", rels)
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "DTD_FORBIDDEN"


def test_check_no_dtd_accepts_a_plain_declaration_line() -> None:
    S.check_no_dtd("xl/workbook.xml", b'<?xml version="1.0"?><workbook/>')


# --- size limits ----------------------------------------------------------------------------

def test_oversized_workbook_xml_is_refused_before_parsing(tmp_path: Path) -> None:
    big = b"<workbook>" + b" " * (S.MAX_WORKBOOK_XML_BYTES + 1) + b"</workbook>"
    with pytest.raises(S.OoxmlSafetyError) as info:
        S.check_part_size("xl/workbook.xml", big)
    assert info.value.code == "PART_TOO_LARGE"


def test_oversized_relationships_xml_is_refused(tmp_path: Path) -> None:
    with pytest.raises(S.OoxmlSafetyError) as info:
        S.check_part_size("xl/_rels/workbook.xml.rels", b"x" * (S.MAX_RELATIONSHIPS_XML_BYTES + 1))
    assert info.value.code == "PART_TOO_LARGE"


def test_oversized_worksheet_xml_is_refused() -> None:
    with pytest.raises(S.OoxmlSafetyError) as info:
        S.check_part_size("xl/worksheets/sheet2.xml", b"x" * (S.MAX_WORKSHEET_XML_BYTES + 1))
    assert info.value.code == "PART_TOO_LARGE"


def test_part_at_exactly_the_limit_is_accepted() -> None:
    S.check_part_size("xl/workbook.xml", b"x" * S.MAX_WORKBOOK_XML_BYTES)


# --- entry-count and total-size limits ---------------------------------------------------------

def test_excessive_entry_count_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "many.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        for i in range(S.MAX_ZIP_ENTRIES + 1):
            z.writestr(f"part{i}.xml", "<x/>")
    with zipfile.ZipFile(path) as archive, pytest.raises(S.OoxmlSafetyError) as info:
        S.check_archive(archive)
    assert info.value.code == "TOO_MANY_ENTRIES"


def test_entry_limit_is_checked_through_the_resolver(tmp_path: Path) -> None:
    path = tmp_path / "many.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        for i in range(S.MAX_ZIP_ENTRIES + 1):
            z.writestr(f"part{i}.xml", "<x/>")
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "TOO_MANY_ENTRIES"


def test_total_uncompressed_size_limit_is_enforced() -> None:
    class FakeInfo:
        def __init__(self, name: str, size: int, compressed: int) -> None:
            self.filename = name
            self.file_size = size
            self.compress_size = compressed

    class FakeArchive:
        def __init__(self, infos) -> None:
            self._infos = infos

        def infolist(self):
            return self._infos

    per_member = S.MAX_MEMBER_UNCOMPRESSED_BYTES
    count = (S.MAX_TOTAL_UNCOMPRESSED_BYTES // per_member) + 2
    infos = [FakeInfo(f"p{i}.xml", per_member, per_member) for i in range(count)]
    with pytest.raises(S.OoxmlSafetyError) as info:
        S.check_archive(FakeArchive(infos))
    assert info.value.code == "PACKAGE_TOO_LARGE"


def test_member_over_the_per_member_limit_is_refused() -> None:
    class FakeInfo:
        filename = "huge.xml"
        file_size = S.MAX_MEMBER_UNCOMPRESSED_BYTES + 1
        compress_size = S.MAX_MEMBER_UNCOMPRESSED_BYTES

    class FakeArchive:
        def infolist(self):
            return [FakeInfo()]

    with pytest.raises(S.OoxmlSafetyError) as info:
        S.check_archive(FakeArchive())
    assert info.value.code == "MEMBER_TOO_LARGE"


def test_suspicious_compression_ratio_is_refused() -> None:
    class FakeInfo:
        filename = "bomb.xml"
        file_size = 100 * 1024 * 1024
        compress_size = 100 * 1024

    class FakeArchive:
        def infolist(self):
            return [FakeInfo()]

    with pytest.raises(S.OoxmlSafetyError) as info:
        S.check_archive(FakeArchive())
    assert info.value.code == "SUSPICIOUS_COMPRESSION"


# --- duplicates and traversal -----------------------------------------------------------------

def test_duplicate_member_names_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "dup.xlsx"
    # Building a duplicate-member archive is deliberate; zipfile warns about it on write.
    with pytest.warns(UserWarning, match="Duplicate name: 'xl/workbook.xml'"):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("xl/workbook.xml", "<a/>")
            z.writestr("xl/workbook.xml", "<b/>")
    with zipfile.ZipFile(path) as archive, pytest.raises(S.OoxmlSafetyError) as info:
        S.check_archive(archive)
    assert info.value.code == "DUPLICATE_MEMBER"


def test_path_traversal_in_a_relationship_target_is_refused(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "../../../etc/passwd", None)]),
        [],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "PATH_ESCAPES_PACKAGE"


# --- malformed XML and unreadable input -------------------------------------------------------

def test_malformed_xml_is_reported_as_a_typed_error(tmp_path: Path) -> None:
    path = _valid_package(tmp_path / "p.xlsx", workbook="<workbook><sheets>")
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "MALFORMED_XML"


def test_non_zip_input_is_reported_as_unreadable(tmp_path: Path) -> None:
    bogus = tmp_path / "bogus.xlsx"
    bogus.write_bytes(b"not a zip")
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(bogus), "Master sheet")
    assert info.value.code == "UNREADABLE_PACKAGE"


# --- normal real workbooks still pass ---------------------------------------------------------

@pytest.mark.parametrize(
    ("source", "sheet"),
    [(SIX_SAY, "Master sheet"), (SIX_TWO_XS, "Master sheet"), (TEMPLATE, "MasterSheet")],
    ids=["6SAY", "62XS", "template"],
)
def test_real_workbooks_pass_all_safety_checks(tmp_path: Path, source: Path, sheet: str) -> None:
    resolution = resolve_worksheet(str(_copy(source, tmp_path)), sheet)
    assert resolution.worksheet_part_path.startswith("xl/worksheets/sheet")


@pytest.mark.parametrize("source", [SIX_SAY, SIX_TWO_XS, TEMPLATE], ids=["6SAY", "62XS", "template"])
def test_real_workbook_is_within_entry_member_and_total_limits(tmp_path: Path, source: Path) -> None:
    path = _copy(source, tmp_path)
    with zipfile.ZipFile(path) as archive:
        S.check_archive(archive)
        infos = archive.infolist()
        assert len(infos) <= S.MAX_ZIP_ENTRIES
        assert all(info.file_size <= S.MAX_MEMBER_UNCOMPRESSED_BYTES for info in infos)
        assert sum(info.file_size for info in infos) <= S.MAX_TOTAL_UNCOMPRESSED_BYTES
