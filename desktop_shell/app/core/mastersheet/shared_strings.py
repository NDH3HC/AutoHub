"""MasterSheet shared-strings table: reuse identical plain entries, append new ones by text splicing. No Qt, no writes.

Existing entries are never reordered, deduplicated or rewritten, so rich-text entries and every index already in use stay
exactly as they are. Only the root `count` and `uniqueCount` attributes change, and only when entries are appended or
references are added or removed.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from app.core.excel import ooxml_safety

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_T_TAG = f"{{{_NS_MAIN}}}t"
_SI = re.compile(r"<si(?:\s[^>]*)?>.*?</si>|<si\s*/>", re.DOTALL)
_ROOT_START = re.compile(r"<sst\b[^>]*>")


class SharedStringsError(Exception):
    """The shared strings part cannot be edited safely. The message is user-safe."""


def text_element(text: str) -> str:
    """A plain `<t>` element. xml:space is always preserved so leading and trailing spaces survive."""
    return f'<t xml:space="preserve">{escape(text)}</t>'


def _is_plain(si: ET.Element) -> bool:
    return len(si) == 1 and si[0].tag == _T_TAG


@dataclass(frozen=True, slots=True)
class SharedStringsEdit:
    """The new part text plus the index assigned to each requested text, in request order."""

    xml: str
    indexes: tuple[int, ...]
    appended: int


class SharedStringTable:
    """Parsed view of one sharedStrings part. Build once per save, then ask for indexes."""

    def __init__(self, xml: str) -> None:
        data = xml.encode("utf-8")
        try:
            ooxml_safety.check_no_dtd("xl/sharedStrings.xml", data)
            root = ET.fromstring(data)
        except ooxml_safety.OoxmlSafetyError as error:
            raise SharedStringsError(error.message) from error
        except ET.ParseError as error:
            raise SharedStringsError("The shared strings part is malformed XML.") from error
        if root.tag != f"{{{_NS_MAIN}}}sst":
            raise SharedStringsError("The shared strings part has an unexpected root element.")
        entries = [child for child in root if child.tag == f"{{{_NS_MAIN}}}si"]
        raw_entries = _SI.findall(xml)
        if len(raw_entries) != len(entries):
            raise SharedStringsError("The shared strings entries could not be located safely.")
        declared_unique = root.get("uniqueCount")
        if declared_unique is not None and declared_unique != str(len(entries)):
            raise SharedStringsError("The shared strings uniqueCount does not match the number of entries.")
        self._xml = xml
        self._count = len(entries)
        self._plain: dict[str, int] = {}
        for index, si in enumerate(entries):
            if _is_plain(si):
                self._plain.setdefault(si[0].text or "", index)

    @property
    def unique_count(self) -> int:
        return self._count

    def index_for(self, text: str) -> int | None:
        return self._plain.get(text)

    def with_changes(self, texts: Sequence[str], count_delta: int) -> SharedStringsEdit:
        """Indexes for `texts` (reusing identical plain entries, appending the rest) and the updated part.

        `count_delta` is the net change in cell references to shared strings made by the caller.
        """
        indexes: list[int] = []
        new_entries: list[str] = []
        pending: dict[str, int] = {}
        for text in texts:
            existing = self._plain.get(text)
            if existing is not None:
                indexes.append(existing)
                continue
            if text not in pending:
                pending[text] = self._count + len(new_entries)
                new_entries.append(f"<si>{text_element(text)}</si>")
            indexes.append(pending[text])

        xml = self._xml
        if new_entries:
            close = xml.rfind("</sst>")
            if close == -1:
                raise SharedStringsError("The shared strings part has no closing element.")
            xml = xml[:close] + "".join(new_entries) + xml[close:]

        start = _ROOT_START.search(xml)
        if start is None:
            raise SharedStringsError("The shared strings root element could not be found.")
        root_tag = start.group(0)
        new_root = _set_attr(root_tag, "uniqueCount", self._count + len(new_entries))
        found = re.search(r'\scount="(\d+)"', root_tag)
        if count_delta != 0 and found is None:
            raise SharedStringsError("The shared strings root has no count attribute to update.")
        if count_delta != 0:
            current = int(found.group(1))
            if current + count_delta < 0:
                raise SharedStringsError("The shared string reference count would become negative.")
            new_root = _set_attr(new_root, "count", current + count_delta)
        xml = xml[: start.start()] + new_root + xml[start.end():]
        return SharedStringsEdit(xml=xml, indexes=tuple(indexes), appended=len(new_entries))


def _set_attr(tag: str, name: str, value: int) -> str:
    if re.search(r'\s%s="[^"]*"' % name, tag):
        return re.sub(r'(\s%s=")[^"]*(")' % name, lambda m: f"{m.group(1)}{value}{m.group(2)}", tag, count=1)
    return tag[:-1] + f' {name}="{value}">' if not tag.endswith("/>") else tag[:-2] + f' {name}="{value}"/>'
