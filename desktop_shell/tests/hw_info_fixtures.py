"""Synthetic HW Info fixtures built in code. No real workbook, email or customer content is stored in the repository.

Identifiers follow the public HW Info patterns (37820-, 0261S, 0261B) and are invented for these tests.
"""

from __future__ import annotations

import io
from email.message import EmailMessage
from pathlib import Path

import openpyxl

OLE2_HEADER = bytes.fromhex("d0cf11e0a1b11ae1") + b"\x00" * 512

HEADER = ("Customer order number (HW parts number)", "S Number", "B Number")


def workbook_bytes(sheets: dict[str, list[list[object]]]) -> bytes:
    """An .xlsx package with the given sheets, each a list of rows."""
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def data_rows(*records: tuple[str, str, str]) -> list[list[object]]:
    return [list(HEADER), *[[honda, s, b] for honda, s, b in records]]


def build_eml(
    path: Path,
    *,
    html: str | None = None,
    text: str | None = None,
    attachments: tuple[tuple[str, bytes], ...] = (),
) -> Path:
    message = EmailMessage()
    message["Subject"] = "synthetic"
    message["From"] = "sender@example.test"
    message["To"] = "recipient@example.test"
    message.set_content(text or "synthetic body")
    if html is not None:
        message.add_alternative(html, subtype="html")
    for name, data in attachments:
        message.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    path.write_bytes(message.as_bytes())
    return path


COMPLETE_HTML = """<html><body><table>
<tr><th>BOSCH HW Ident no. (Sachnummer HW)</th><th>BOSCH HW Development Number (B-Nummer)</th>
<th>Customer order number (HW parts number)</th><th>Field 15 Customer part number</th></tr>
<tr><td>0261S10A2Y</td><td>0261B00CE7</td><td>37820-62X -MD10-M6</td><td>37805-62X-MD10</td></tr>
</table></body></html>"""

INCOMPLETE_HTML = """<html><body><table>
<tr><th>BOSCH HW Ident no. (Sachnummer HW)</th><th>BOSCH HW Development Number (B-Nummer)</th>
<th>Customer order number (HW parts number)</th></tr>
<tr><td></td><td></td><td>37820-62X -MD10-M6</td></tr>
</table></body></html>"""

TAB_TEXT_TABLE = (
    "Hello,\n"
    "\tVariant\tMarket\tBOSCH HW Ident no.\n"
    "(Sachnummer HW\tBOSCH HW Development Number\n"
    "(B-Nummer)\tCustomer order number\n"
    "(HW parts number)\n"
    "1\t5BF-G160\tKG\t0261S10C2F\t0261B00E52-00\t37820-5BF-G160-M6\n"
)
