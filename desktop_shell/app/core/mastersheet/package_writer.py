"""Builds a patched copy of a MasterSheet workbook package. Only the worksheet, and sharedStrings when a new string is
appended, may change. No Qt, no writes to the source.

The package is read from bytes already loaded at open, so the baseline and the written copy come from one source.
The patched copy is written to a caller-provided temporary path, reopened, and compared part by part with the
original before the caller can use it. Any change outside the expected parts fails the build.
"""

from __future__ import annotations

import io
import re
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from app.core.excel import ooxml_safety
from app.core.excel.ooxml_dates import read_date1904
from app.core.excel.ooxml_package import WORKBOOK_PART, OoxmlPackageError, resolve_worksheet
from app.core.excel.ooxml_safety import OoxmlSafetyError
from app.core.mastersheet.document import MasterSheetDocument
from app.core.mastersheet.writer import PatchIssue, patch_worksheet

ERR_PACKAGE_INVALID = "PACKAGE_INVALID"
ERR_UNSAFE_NAME = "UNSAFE_PART_NAME"
ERR_UNSUPPORTED_ENCODING = "UNSUPPORTED_ENCODING"
ERR_PATCH_REJECTED = "PATCH_REJECTED"
ERR_WRITE_FAILED = "WRITE_FAILED"
ERR_UNEXPECTED_CHANGE = "UNEXPECTED_PART_CHANGE"

_UTF8_BOM = b"\xef\xbb\xbf"
_DECLARED_ENCODING = re.compile(rb"^\s*<\?xml[^>]*encoding\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_READ_ERRORS = (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, zlib.error)


class PackageWriteError(Exception):
    """A package could not be patched safely. `code` is stable for tests and logs; `reason` is user-safe."""

    def __init__(self, code: str, reason: str, issues: tuple[PatchIssue, ...] = ()) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.issues = tuple(issues)


@dataclass(frozen=True, slots=True)
class PackageComparison:
    """Part-by-part result of comparing the original and patched packages (decompressed bytes)."""

    expected_changed: tuple[str, ...]
    actual_changed: tuple[str, ...]
    unexpected_changed: tuple[str, ...]
    added: tuple[str, ...]
    removed: tuple[str, ...]
    unchanged: tuple[str, ...]

    @property
    def verified(self) -> bool:
        return not (self.unexpected_changed or self.added or self.removed)


@dataclass(frozen=True, slots=True)
class PackageBuild:
    output: Path
    worksheet_part: str
    shared_strings_part: str | None
    changed_parts: tuple[str, ...]
    patched_coordinates: tuple[str, ...]
    comparison: PackageComparison


def _check_name(name: str) -> None:
    stripped = name.rstrip("/")
    segments = stripped.split("/")
    if not stripped or "\\" in name or stripped.startswith("/") or ".." in segments or ":" in segments[0]:
        raise PackageWriteError(ERR_UNSAFE_NAME, "The workbook contains an unsafe part name.")


def read_package(package: bytes) -> tuple[list[zipfile.ZipInfo], dict[str, bytes]]:
    """Every member in original order with its decompressed bytes. Reading checks each member's CRC."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(package))
    except (zipfile.BadZipFile, OSError) as error:
        raise PackageWriteError(ERR_PACKAGE_INVALID, "The workbook is not a readable OOXML package.") from error
    with archive:
        try:
            ooxml_safety.check_archive(archive)
        except OoxmlSafetyError as error:
            raise PackageWriteError(error.code, error.message) from error
        infos = archive.infolist()
        members: dict[str, bytes] = {}
        for info in infos:
            _check_name(info.filename)
            try:
                members[info.filename] = archive.read(info.filename)
            except _READ_ERRORS as error:
                raise PackageWriteError(ERR_PACKAGE_INVALID, "A workbook part could not be read.") from error
    return infos, members


def _decode_part(data: bytes, name: str) -> tuple[bytes, str]:
    """Split off a UTF-8 BOM and decode strictly. Only UTF-8 parts are rewritten; anything else is refused."""
    prefix = _UTF8_BOM if data.startswith(_UTF8_BOM) else b""
    body = data[len(prefix):]
    declared = _DECLARED_ENCODING.match(body)
    if declared and declared.group(1).decode("ascii", "replace").lower().replace("_", "-") not in ("utf-8", "utf8"):
        raise PackageWriteError(ERR_UNSUPPORTED_ENCODING, f"Part {name} uses an encoding that cannot be rewritten.")
    try:
        return prefix, body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PackageWriteError(ERR_UNSUPPORTED_ENCODING, f"Part {name} is not valid UTF-8.") from error


def _write_package(
    output: Path,
    infos: list[zipfile.ZipInfo],
    members: dict[str, bytes],
    replacements: dict[str, bytes],
) -> None:
    try:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for info in infos:
                entry = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                entry.compress_type = (
                    info.compress_type
                    if info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    else zipfile.ZIP_DEFLATED
                )
                entry.external_attr = info.external_attr
                target.writestr(entry, replacements.get(info.filename, members[info.filename]))
    except (OSError, ValueError) as error:
        raise PackageWriteError(ERR_WRITE_FAILED, "The patched copy could not be written.") from error


def compare_packages(
    before: dict[str, bytes], after: dict[str, bytes], expected: set[str]
) -> PackageComparison:
    """Compare decompressed parts. Only names in `expected` may differ; additions and removals always fail."""
    before_names, after_names = set(before), set(after)
    common = before_names & after_names
    actual = tuple(sorted(name for name in common if before[name] != after[name]))
    return PackageComparison(
        expected_changed=tuple(sorted(expected)),
        actual_changed=actual,
        unexpected_changed=tuple(name for name in actual if name not in expected),
        added=tuple(sorted(after_names - before_names)),
        removed=tuple(sorted(before_names - after_names)),
        unchanged=tuple(sorted(name for name in common if before[name] == after[name])),
    )


def build_patched_package(package: bytes, output: Path, document: MasterSheetDocument) -> PackageBuild:
    """Write a patched copy of `package` to `output` and verify it part by part. The source is never touched.

    Raises PackageWriteError with a stable code. On error the caller removes `output`.
    """
    try:
        resolution = resolve_worksheet(io.BytesIO(package), document.model.sheet_name)
    except OoxmlPackageError as error:
        raise PackageWriteError(error.code, error.message) from error

    infos, members = read_package(package)
    worksheet_part = resolution.worksheet_part_path
    shared_part = resolution.shared_strings_part_path
    if worksheet_part not in members or WORKBOOK_PART not in members:
        raise PackageWriteError(ERR_PACKAGE_INVALID, "The workbook is missing a required part.")

    try:
        date1904 = read_date1904(members[WORKBOOK_PART])
    except OoxmlPackageError as error:
        raise PackageWriteError(error.code, error.message) from error

    ws_prefix, ws_text = _decode_part(members[worksheet_part], worksheet_part)
    sst_prefix, sst_text = b"", None
    if shared_part is not None:
        sst_prefix, sst_text = _decode_part(members[shared_part], shared_part)

    result = patch_worksheet(ws_text, document, date1904=date1904, shared_strings_xml=sst_text)
    if not result.ok:
        reason = result.issues[0].reason if result.issues else "The changes could not be written."
        raise PackageWriteError(ERR_PATCH_REJECTED, reason, result.issues)

    replacements = {worksheet_part: ws_prefix + result.worksheet_xml.encode("utf-8")}
    if result.shared_strings_xml is not None and shared_part is not None:
        replacements[shared_part] = sst_prefix + result.shared_strings_xml.encode("utf-8")

    _write_package(output, infos, members, replacements)

    _, written = read_package(output.read_bytes())
    comparison = compare_packages(members, written, set(replacements))
    if not comparison.verified:
        raise PackageWriteError(ERR_UNEXPECTED_CHANGE, "The patched copy changed parts it should not change.")

    return PackageBuild(
        output=output,
        worksheet_part=worksheet_part,
        shared_strings_part=shared_part if shared_part in replacements else None,
        changed_parts=comparison.actual_changed,
        patched_coordinates=result.patched_coordinates,
        comparison=comparison,
    )
