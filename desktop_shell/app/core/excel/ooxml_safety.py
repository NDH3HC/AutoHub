"""Safety limits and pre-parse checks for OOXML packages opened from user-selected workbooks. No Qt, no writes.

Security boundary: XML is parsed with the standard library parser. Any DTD or entity declaration is refused before
parsing, so no entity can be defined and nothing can be expanded or fetched. Limits bound the work done per package.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass

# Named limits. Real MasterSheet packages are far below these (the largest sample is about 1.5 MB compressed).
MAX_ZIP_ENTRIES = 2000
MAX_TOTAL_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_MEMBER_UNCOMPRESSED_BYTES = 128 * 1024 * 1024
MAX_WORKBOOK_XML_BYTES = 8 * 1024 * 1024
MAX_RELATIONSHIPS_XML_BYTES = 2 * 1024 * 1024
MAX_WORKSHEET_XML_BYTES = 64 * 1024 * 1024
MAX_SHARED_STRINGS_XML_BYTES = 64 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200
_RATIO_MIN_COMPRESSED_BYTES = 64 * 1024  # small members may compress well without being suspicious

_DECLARATION = re.compile(rb"<!\s*[A-Za-z]")  # any markup declaration: DOCTYPE, ENTITY, ELEMENT, ATTLIST, ...


class OoxmlSafetyError(Exception):
    """A package or part exceeds a safety limit or contains a construct the writer refuses to parse."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class PackageLimits:
    max_entries: int = MAX_ZIP_ENTRIES
    max_total_uncompressed: int = MAX_TOTAL_UNCOMPRESSED_BYTES
    max_member_uncompressed: int = MAX_MEMBER_UNCOMPRESSED_BYTES
    max_compression_ratio: int = MAX_COMPRESSION_RATIO


DEFAULT_LIMITS = PackageLimits()

# Per-part caps applied before the part is parsed.
PART_SIZE_LIMITS: dict[str, int] = {
    "xl/workbook.xml": MAX_WORKBOOK_XML_BYTES,
    "xl/_rels/workbook.xml.rels": MAX_RELATIONSHIPS_XML_BYTES,
    "xl/sharedStrings.xml": MAX_SHARED_STRINGS_XML_BYTES,
}
WORKSHEET_PART_LIMIT = MAX_WORKSHEET_XML_BYTES


def check_archive(archive: zipfile.ZipFile, limits: PackageLimits = DEFAULT_LIMITS) -> None:
    """Refuse packages with too many entries, oversized members, or suspicious compression before any part is read."""
    infos = archive.infolist()
    if len(infos) > limits.max_entries:
        raise OoxmlSafetyError("TOO_MANY_ENTRIES", f"The workbook has {len(infos)} parts; the limit is {limits.max_entries}.")
    names = [info.filename for info in infos]
    if len(names) != len(set(names)):
        raise OoxmlSafetyError("DUPLICATE_MEMBER", "The workbook package contains duplicate part names.")
    total = 0
    for info in infos:
        size = info.file_size
        total += size
        if size > limits.max_member_uncompressed:
            raise OoxmlSafetyError("MEMBER_TOO_LARGE", f"Part {info.filename} is too large to open safely.")
        if info.compress_size >= _RATIO_MIN_COMPRESSED_BYTES and info.compress_size and (
            size / info.compress_size > limits.max_compression_ratio
        ):
            raise OoxmlSafetyError("SUSPICIOUS_COMPRESSION", f"Part {info.filename} has a suspicious compression ratio.")
    if total > limits.max_total_uncompressed:
        raise OoxmlSafetyError("PACKAGE_TOO_LARGE", "The workbook is too large to open safely once unpacked.")


def check_part_size(name: str, data: bytes) -> None:
    """Refuse an XML part above its per-part cap before it is parsed."""
    cap = PART_SIZE_LIMITS.get(name, WORKSHEET_PART_LIMIT if name.startswith("xl/worksheets/") else None)
    if cap is not None and len(data) > cap:
        raise OoxmlSafetyError("PART_TOO_LARGE", f"Part {name} is larger than the safety limit.")


def check_no_dtd(name: str, data: bytes) -> None:
    """Refuse any markup declaration (<!...>) in a part; workbook XML never needs one, so none is parsed."""
    if _DECLARATION.search(data):
        raise OoxmlSafetyError("DTD_FORBIDDEN", f"Part {name} declares a DTD or entity, which is refused.")
