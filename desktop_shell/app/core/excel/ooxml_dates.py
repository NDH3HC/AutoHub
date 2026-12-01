"""Workbook date system: read `date1904` from xl/workbook.xml. No Qt, no writes.

The serial conversion stays in the MasterSheet writer; this module only reports which date system the package uses.
"""

from __future__ import annotations

from xml.etree import ElementTree as ET

from app.core.excel import ooxml_safety
from app.core.excel.ooxml_package import OoxmlPackageError

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_TRUE = frozenset({"1", "true"})
_FALSE = frozenset({"0", "false"})


def read_date1904(workbook_xml: bytes) -> bool:
    """True when the workbook uses the 1904 date system. Missing means 1900; a non-boolean value is an error."""
    try:
        ooxml_safety.check_no_dtd("xl/workbook.xml", workbook_xml)
        root = ET.fromstring(workbook_xml)
    except ooxml_safety.OoxmlSafetyError as error:
        raise OoxmlPackageError(error.code, error.message) from error
    except ET.ParseError as error:
        raise OoxmlPackageError("MALFORMED_XML", "xl/workbook.xml is malformed XML.") from error
    props = root.find(f"{{{_NS_MAIN}}}workbookPr")
    if props is None or props.get("date1904") is None:
        return False
    value = props.get("date1904").strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise OoxmlPackageError("INVALID_DATE_SYSTEM", f"Unsupported date1904 value: {value!r}")
