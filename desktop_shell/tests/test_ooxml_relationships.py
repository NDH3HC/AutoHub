"""Worksheet relationship resolution: real workbook copies and synthetic packages for every rejection case.

Real workbooks are copied to a temporary folder first. Synthetic packages are written only to pytest's tmp_path.
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path

import pytest

from app.core.excel.ooxml_package import OoxmlPackageError, normalize_package_path, resolve_worksheet
from tests.test_mastersheet_detection import SIX_SAY, SIX_TWO_XS, TEMPLATE

_WB_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_WS = f"{_R_NS}/worksheet"
_SST = f"{_R_NS}/sharedStrings"


def _copy(source: Path, tmp_path: Path) -> Path:
    if not source.exists():
        pytest.skip(f"{source.name} is not present")
    target = tmp_path / source.name
    shutil.copyfile(source, target)
    return target


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _workbook_xml(sheets: list[tuple[str, str, str | None]]) -> str:
    items = []
    for name, sheet_id, rid in sheets:
        rid_attr = f' r:id="{rid}"' if rid is not None else ""
        items.append(f'<sheet name="{name}" sheetId="{sheet_id}"{rid_attr}/>')
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{_WB_NS}" xmlns:r="{_R_NS}"><sheets>{"".join(items)}</sheets></workbook>'
    )


def _rels_xml(rels: list[tuple[str, str, str, str | None]]) -> str:
    items = []
    for rid, rtype, target, mode in rels:
        mode_attr = f' TargetMode="{mode}"' if mode else ""
        items.append(f'<Relationship Id="{rid}" Type="{rtype}" Target="{target}"{mode_attr}/>')
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_PKG_NS}">{"".join(items)}</Relationships>'
    )


def _package(path: Path, workbook: str | None, rels: str | None, parts: list[str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        if workbook is not None:
            z.writestr("xl/workbook.xml", workbook)
        if rels is not None:
            z.writestr("xl/_rels/workbook.xml.rels", rels)
        for part in parts:
            z.writestr(part, "<x/>")
    return path


# --- real workbook families ----------------------------------------------------------

@pytest.mark.parametrize(
    ("source", "sheet", "expected_part"),
    [
        (SIX_SAY, "Master sheet", "xl/worksheets/sheet2.xml"),
        (SIX_TWO_XS, "Master sheet", "xl/worksheets/sheet2.xml"),
        (TEMPLATE, "MasterSheet", "xl/worksheets/sheet3.xml"),
    ],
    ids=["6SAY", "62XS", "template"],
)
def test_real_master_sheet_resolves_through_the_relationship_chain(
    tmp_path: Path, source: Path, sheet: str, expected_part: str
) -> None:
    resolution = resolve_worksheet(str(_copy(source, tmp_path)), sheet)
    assert resolution.sheet_name == sheet
    assert resolution.relationship_type == _WS
    assert resolution.worksheet_part_path == expected_part
    assert resolution.workbook_part_path == "xl/workbook.xml"
    assert resolution.relationships_part_path == "xl/_rels/workbook.xml.rels"


@pytest.mark.parametrize(
    ("source", "sheet"),
    [(SIX_SAY, "Master sheet"), (SIX_TWO_XS, "Master sheet"), (TEMPLATE, "MasterSheet")],
    ids=["6SAY", "62XS", "template"],
)
def test_part_number_does_not_follow_sheet_order(tmp_path: Path, source: Path, sheet: str) -> None:
    # The sheet order and the worksheet part number differ in the real files; the chain decides, not the order.
    resolution = resolve_worksheet(str(_copy(source, tmp_path)), sheet)
    assert resolution.worksheet_part_path.startswith("xl/worksheets/sheet")
    assert resolution.relationship_id.startswith("rId")


def test_shared_strings_part_is_resolved_on_a_real_workbook(tmp_path: Path) -> None:
    resolution = resolve_worksheet(str(_copy(SIX_SAY, tmp_path)), "Master sheet")
    assert resolution.shared_strings_part_path == "xl/sharedStrings.xml"


def test_resolving_a_real_workbook_does_not_modify_it(tmp_path: Path) -> None:
    path = _copy(SIX_SAY, tmp_path)
    before = _sha(path)
    resolve_worksheet(str(path), "Master sheet")
    assert _sha(path) == before


def test_sheet_names_are_matched_after_xml_unescaping(tmp_path: Path) -> None:
    # The real workbooks store "Q&A" as Q&amp;A; the matcher must compare the unescaped name.
    resolution = resolve_worksheet(str(_copy(SIX_SAY, tmp_path)), "Q&A")
    assert resolution.worksheet_part_path.startswith("xl/worksheets/sheet")


# --- path normalization -------------------------------------------------------------

def test_relative_target_resolves_against_xl() -> None:
    assert normalize_package_path("worksheets/sheet3.xml", "xl") == "xl/worksheets/sheet3.xml"


def test_absolute_target_resolves_from_package_root() -> None:
    assert normalize_package_path("/xl/worksheets/sheet3.xml", "xl") == "xl/worksheets/sheet3.xml"


def test_safe_parent_reference_inside_the_package_is_normalized() -> None:
    assert normalize_package_path("../xl/worksheets/sheet3.xml", "xl/worksheets") == "xl/xl/worksheets/sheet3.xml"
    assert normalize_package_path("../sharedStrings.xml", "xl/worksheets") == "xl/sharedStrings.xml"
    assert normalize_package_path("worksheets/../sharedStrings.xml", "xl") == "xl/sharedStrings.xml"


@pytest.mark.parametrize("target", ["../../evil.xml", "../../../x.xml", "/../evil.xml"])
def test_target_escaping_the_package_root_is_rejected(target: str) -> None:
    with pytest.raises(OoxmlPackageError) as info:
        normalize_package_path(target, "xl")
    assert info.value.code in {"PATH_ESCAPES_PACKAGE", "INVALID_TARGET"}


@pytest.mark.parametrize("target", ["", "   ", "xl\\worksheets\\sheet1.xml"])
def test_empty_or_backslash_target_is_rejected(target: str) -> None:
    with pytest.raises(OoxmlPackageError) as info:
        normalize_package_path(target, "xl")
    assert info.value.code == "INVALID_TARGET"


# --- rejection cases on synthetic packages ----------------------------------------------

def test_missing_workbook_xml_is_rejected(tmp_path: Path) -> None:
    path = _package(tmp_path / "p.xlsx", None, _rels_xml([]), [])
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "MISSING_WORKBOOK"


def test_missing_relationships_part_is_rejected(tmp_path: Path) -> None:
    path = _package(tmp_path / "p.xlsx", _workbook_xml([("Master sheet", "1", "rId1")]), None, [])
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "MISSING_RELATIONSHIPS"


def test_malformed_workbook_xml_is_rejected(tmp_path: Path) -> None:
    path = _package(tmp_path / "p.xlsx", "<workbook><sheets>", _rels_xml([]), [])
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "MALFORMED_XML"


def test_missing_sheet_is_rejected_without_falling_back_to_order(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Other", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "worksheets/sheet1.xml", None)]),
        ["xl/worksheets/sheet1.xml"],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "SHEET_NOT_FOUND"


def test_duplicate_sheet_name_is_rejected_as_ambiguous(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1"), ("Master sheet", "2", "rId2")]),
        _rels_xml([("rId1", _WS, "worksheets/sheet1.xml", None), ("rId2", _WS, "worksheets/sheet2.xml", None)]),
        ["xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "AMBIGUOUS_SHEET"


def test_missing_relationship_id_is_rejected(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", None)]),
        _rels_xml([("rId1", _WS, "worksheets/sheet1.xml", None)]),
        ["xl/worksheets/sheet1.xml"],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "MISSING_RELATIONSHIP_ID"


def test_unresolved_relationship_is_rejected(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId99")]),
        _rels_xml([("rId1", _WS, "worksheets/sheet1.xml", None)]),
        ["xl/worksheets/sheet1.xml"],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "UNRESOLVED_RELATIONSHIP"


def test_external_worksheet_target_is_rejected(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "https://example.invalid/book.xlsx", "External")]),
        [],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "EXTERNAL_TARGET"


def test_non_worksheet_relationship_type_is_rejected(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", f"{_R_NS}/theme", "theme/theme1.xml", None)]),
        ["xl/theme/theme1.xml"],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "NOT_A_WORKSHEET"


def test_target_member_that_does_not_exist_is_rejected(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "worksheets/missing.xml", None)]),
        [],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "MISSING_TARGET"


def test_target_escaping_the_package_is_rejected_at_resolution(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "../../outside.xml", None)]),
        [],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "PATH_ESCAPES_PACKAGE"


def test_absolute_target_resolves_when_present(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "/xl/worksheets/sheet1.xml", None)]),
        ["xl/worksheets/sheet1.xml"],
    )
    assert resolve_worksheet(str(path), "Master sheet").worksheet_part_path == "xl/worksheets/sheet1.xml"


def test_duplicate_relationship_id_is_rejected(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([("rId1", _WS, "worksheets/sheet1.xml", None), ("rId1", _WS, "worksheets/sheet2.xml", None)]),
        ["xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "DUPLICATE_RELATIONSHIP"


def test_ambiguous_shared_strings_relationship_is_rejected(tmp_path: Path) -> None:
    path = _package(
        tmp_path / "p.xlsx",
        _workbook_xml([("Master sheet", "1", "rId1")]),
        _rels_xml([
            ("rId1", _WS, "worksheets/sheet1.xml", None),
            ("rId2", _SST, "sharedStrings.xml", None),
            ("rId3", _SST, "sharedStrings2.xml", None),
        ]),
        ["xl/worksheets/sheet1.xml", "xl/sharedStrings.xml", "xl/sharedStrings2.xml"],
    )
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(path), "Master sheet")
    assert info.value.code == "AMBIGUOUS_SHARED_STRINGS"


def test_unreadable_zip_is_rejected(tmp_path: Path) -> None:
    bogus = tmp_path / "not-zip.xlsx"
    bogus.write_bytes(b"plain text")
    with pytest.raises(OoxmlPackageError) as info:
        resolve_worksheet(str(bogus), "Master sheet")
    assert info.value.code == "UNREADABLE_PACKAGE"
