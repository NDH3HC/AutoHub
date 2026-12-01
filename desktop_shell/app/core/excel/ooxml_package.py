"""OOXML package helpers: resolve a worksheet part through the workbook relationship chain. No Qt, no writes.

The worksheet part is never guessed from a sheet number or position. The chain is:
workbook.xml <sheet name, r:id> -> xl/_rels/workbook.xml.rels <Relationship Id, Target> -> ZIP member.
"""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass, field
from typing import BinaryIO
from xml.etree import ElementTree as ET

from app.core.excel import ooxml_safety
from app.core.excel.ooxml_safety import OoxmlSafetyError

WORKBOOK_PART = "xl/workbook.xml"
WORKBOOK_RELS_PART = "xl/_rels/workbook.xml.rels"

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_WORKSHEET_TYPE = f"{_NS_REL_DOC}/worksheet"
_SHARED_STRINGS_TYPE = f"{_NS_REL_DOC}/sharedStrings"


class OoxmlPackageError(Exception):
    """A package cannot be used safely. The message is actionable and never leaves the workbook modified."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class WorksheetResolution:
    """The verified link from a sheet name to its worksheet XML part."""

    sheet_name: str
    sheet_id: str
    relationship_id: str
    relationship_type: str
    workbook_part_path: str
    relationships_part_path: str
    worksheet_part_path: str
    shared_strings_part_path: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)


def normalize_package_path(target: str, base_dir: str) -> str:
    """Resolve a relationship target against the directory of its source part, staying inside the package.

    `/xl/x.xml` is package-absolute; anything else is relative to `base_dir`. Targets that climb above the package
    root (or are empty) are rejected, never clamped.
    """
    if not target or "\\" in target or target.strip() != target:
        raise OoxmlPackageError("INVALID_TARGET", f"Invalid relationship target: {target!r}")
    if target.startswith("/"):
        candidate = target.lstrip("/")
    else:
        candidate = posixpath.join(base_dir, target) if base_dir else target
    parts: list[str] = []
    for segment in candidate.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            if not parts:
                raise OoxmlPackageError("PATH_ESCAPES_PACKAGE", f"Target escapes the package root: {target!r}")
            parts.pop()
            continue
        parts.append(segment)
    if not parts:
        raise OoxmlPackageError("INVALID_TARGET", f"Invalid relationship target: {target!r}")
    return "/".join(parts)


def _parse_xml(data: bytes, part: str) -> ET.Element:
    try:
        ooxml_safety.check_no_dtd(part, data)
        return ET.fromstring(data)
    except OoxmlSafetyError as error:
        raise OoxmlPackageError(error.code, error.message) from error
    except ET.ParseError as error:
        raise OoxmlPackageError("MALFORMED_XML", f"{part} is malformed XML.") from error


def _read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    try:
        data = archive.read(name)
    except KeyError as error:
        raise OoxmlPackageError("MISSING_PART", f"Package part is missing: {name}") from error
    try:
        ooxml_safety.check_part_size(name, data)
    except OoxmlSafetyError as error:
        raise OoxmlPackageError(error.code, error.message) from error
    return data


def resolve_worksheet(path: str | BinaryIO, sheet_name: str) -> WorksheetResolution:
    """Resolve the worksheet part of the sheet named `sheet_name` in the workbook package at `path`.

    `path` may be a file path or a seekable binary stream holding the package. Raises OoxmlPackageError for every
    case that cannot be proven unique and valid. Never reads by sheet order.
    """
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as error:
        raise OoxmlPackageError("UNREADABLE_PACKAGE", "The workbook is not a readable OOXML package.") from error
    with archive:
        try:
            ooxml_safety.check_archive(archive)
        except OoxmlSafetyError as error:
            raise OoxmlPackageError(error.code, error.message) from error
        names = set(archive.namelist())
        if WORKBOOK_PART not in names:
            raise OoxmlPackageError("MISSING_WORKBOOK", "The package has no xl/workbook.xml part.")
        if WORKBOOK_RELS_PART not in names:
            raise OoxmlPackageError("MISSING_RELATIONSHIPS", "The package has no workbook relationships part.")
        workbook = _parse_xml(_read_member(archive, WORKBOOK_PART), WORKBOOK_PART)
        relationships = _parse_xml(_read_member(archive, WORKBOOK_RELS_PART), WORKBOOK_RELS_PART)

        matches = [
            sheet
            for sheet in workbook.iter(f"{{{_NS_MAIN}}}sheet")
            if sheet.get("name") == sheet_name
        ]
        if not matches:
            raise OoxmlPackageError("SHEET_NOT_FOUND", f"No worksheet named {sheet_name!r} is in the workbook.")
        if len(matches) > 1:
            raise OoxmlPackageError("AMBIGUOUS_SHEET", f"More than one worksheet is named {sheet_name!r}.")
        sheet = matches[0]
        sheet_id = sheet.get("sheetId", "")
        relationship_id = sheet.get(f"{{{_NS_REL_DOC}}}id")
        if not relationship_id:
            raise OoxmlPackageError("MISSING_RELATIONSHIP_ID", f"Sheet {sheet_name!r} has no relationship ID.")

        by_id = _relationships_by_id(relationships)
        if relationship_id not in by_id:
            raise OoxmlPackageError("UNRESOLVED_RELATIONSHIP", f"Relationship {relationship_id} was not found.")
        rel = by_id[relationship_id]
        if rel.get("TargetMode") == "External":
            raise OoxmlPackageError("EXTERNAL_TARGET", f"Sheet {sheet_name!r} points outside the workbook.")
        if rel.get("Type") != _WORKSHEET_TYPE:
            raise OoxmlPackageError("NOT_A_WORKSHEET", f"Relationship {relationship_id} is not a worksheet.")

        worksheet_part = normalize_package_path(rel.get("Target", ""), base_dir="xl")
        if worksheet_part not in names:
            raise OoxmlPackageError("MISSING_TARGET", f"Worksheet part {worksheet_part} is not in the package.")

        shared_rels = [r for r in by_id.values() if r.get("Type") == _SHARED_STRINGS_TYPE]
        if len(shared_rels) > 1:
            raise OoxmlPackageError("AMBIGUOUS_SHARED_STRINGS", "The workbook has more than one shared strings part.")
        shared = shared_rels[0] if shared_rels else None
        shared_path = normalize_package_path(shared.get("Target", ""), base_dir="xl") if shared is not None else None
        if shared_path is not None and shared_path not in names:
            raise OoxmlPackageError("MISSING_TARGET", f"Shared strings part {shared_path} is not in the package.")

        return WorksheetResolution(
            sheet_name=sheet_name,
            sheet_id=sheet_id,
            relationship_id=relationship_id,
            relationship_type=rel.get("Type", ""),
            workbook_part_path=WORKBOOK_PART,
            relationships_part_path=WORKBOOK_RELS_PART,
            worksheet_part_path=worksheet_part,
            shared_strings_part_path=shared_path,
        )


def _relationships_by_id(relationships: ET.Element) -> dict[str, ET.Element]:
    """Relationship elements keyed by Id. A duplicate Id makes the chain ambiguous, so it is rejected."""
    result: dict[str, ET.Element] = {}
    for rel in relationships.iter(f"{{{_NS_PKG_REL}}}Relationship"):
        rel_id = rel.get("Id", "")
        if rel_id in result:
            raise OoxmlPackageError("DUPLICATE_RELATIONSHIP", f"Relationship ID {rel_id} is defined twice.")
        result[rel_id] = rel
    return result
