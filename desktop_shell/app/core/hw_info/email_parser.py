"""HW Info from an email: structured HTML table, then plain-text table, then Excel attachment. Conservative throughout.

A table is used only when its header names a Honda part number column and an S or B Number column. Tables with
cell spans are not expanded (that would shift values), and plain-text tables are used only when every data line
splits into the header's column count.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from lxml import html as lxml_html

from app.core.hw_info import aliases as A
from app.core.hw_info.email_source import EmailContent, read_email
from app.core.hw_info.errors import HwInfoReadError, SourceWarning, WarningCode
from app.core.hw_info.excel_reader import read_excel_bytes
from app.core.hw_info.models import HwInfoDataset, HwInfoRecord, HwInfoSourceType
from app.core.hw_info.normalize import comparison_key, display, honda_pattern_matches
from app.core.hw_info.records import build_record

_logger = logging.getLogger(__name__)
_SPAN_ATTRS = ("colspan", "rowspan")
_PLAIN_SEPARATOR = re.compile(r"\t+|\s{2,}|\|")


def _layout_from_headers(headers: list[Any]) -> dict[str, int] | None:
    """Field to column index from header texts, or None unless a Honda column and an S or B column exist."""
    columns: dict[str, int] = {}
    for index, header in enumerate(headers):
        field = A.field_for_header(header)
        if field is not None and field not in columns:
            columns[field] = index
    if A.HONDA in columns and (A.S_NUMBER in columns or A.B_NUMBER in columns):
        return columns
    return None


def _html_rows(table: Any) -> tuple[list[list[str]], bool]:
    """Text rows of a table and whether any cell has a span (spanned tables are not used)."""
    rows: list[list[str]] = []
    spanned = False
    for tr in table.xpath(".//tr"):
        cells: list[str] = []
        for cell in tr:
            if cell.tag not in ("td", "th"):
                continue
            if any(cell.get(attr) not in (None, "1") for attr in _SPAN_ATTRS):
                spanned = True
            cells.append(display(cell.text_content()))
        if any(cells):
            rows.append(cells)
    return rows, spanned


def parse_html_tables(html: str, *, source_name: str, warnings: list[str]) -> list[HwInfoRecord]:
    try:
        document = lxml_html.fromstring(html)
    except Exception:  # noqa: BLE001 - malformed markup is reported, not raised
        warnings.append("The HTML body could not be parsed.")
        return []
    records: list[HwInfoRecord] = []
    for table_index, table in enumerate(document.xpath("//table"), start=1):
        rows, spanned = _html_rows(table)
        if not rows:
            continue
        layout = _find_layout(rows)
        if layout is None:
            continue
        header_index, columns = layout
        if spanned:
            warnings.append(f"HTML table {table_index} has merged cells and was not used.")
            continue
        _logger.debug("hw_info.email.html table=%d header_row=%d fields=%s", table_index, header_index, sorted(columns))
        for row_index, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
            cells = {field: row[col] if col < len(row) else None for field, col in columns.items()}
            record = build_record(
                cells,
                source_type=HwInfoSourceType.EMAIL,
                source_name=source_name,
                source_location=f"HTML table {table_index}, row {row_index}",
                source_row=row_index,
                warnings=warnings,
            )
            if record is not None:
                records.append(record)
    return records


def _find_layout(rows: list[list[str]]) -> tuple[int, dict[str, int]] | None:
    for index, row in enumerate(rows[:5]):
        columns = _layout_from_headers(row)
        if columns is not None:
            return index, columns
    return None


_MAX_HEADER_LINES = 6


def _tab_cells(line: str) -> list[str]:
    """Tab-separated cells with empty cells kept, so column positions are never shifted."""
    return [display(cell) for cell in line.split("\t")]


def _is_data_line(pieces: list[str]) -> bool:
    """A data line starts with a row number or a Honda part number; a wrapped header continuation never does."""
    return bool(pieces) and (pieces[0].isdigit() or honda_pattern_matches(pieces[0]))


def _header_from_lines(lines: list[str], start: int) -> tuple[list[str], int] | None:
    """Header cells rebuilt from wrapped lines. Continuation lines extend the last cell until a data line."""
    cells = _tab_cells(lines[start])
    if not any(A.field_for_header(cell) for cell in cells):
        return None
    index = start + 1
    while index < len(lines) and index - start <= _MAX_HEADER_LINES:
        pieces = _tab_cells(lines[index])
        if _is_data_line(pieces) or len(pieces) == len(cells):
            break
        cells = cells[:-1] + [f"{cells[-1]} {pieces[0]}".strip()] + pieces[1:]
        index += 1
    if _layout_from_headers(cells) is None:
        return None
    return cells, index


def parse_plain_text_table(text: str, *, source_name: str, warnings: list[str]) -> list[HwInfoRecord]:
    """A tab-separated table with a recognised header. A data line is used only when its cell count matches the header."""
    lines = [line for line in text.splitlines() if line.strip()]
    for start in range(len(lines)):
        found = _header_from_lines(lines, start)
        if found is None:
            continue
        headers, data_start = found
        columns = _layout_from_headers(headers)
        if columns is None:
            continue
        records: list[HwInfoRecord] = []
        for row_index in range(data_start, len(lines)):
            cells = _tab_cells(lines[row_index])
            if len(cells) != len(headers):
                if _is_data_line(cells):
                    warnings.append(f"Text line {row_index + 1}: cell count differs from the header; row not used.")
                break
            record = build_record(
                {field: cells[col] for field, col in columns.items()},
                source_type=HwInfoSourceType.EMAIL,
                source_name=source_name,
                source_location=f"text line {row_index + 1}",
                source_row=row_index + 1,
                warnings=warnings,
            )
            if record is not None:
                records.append(record)
        return records
    return []


def read_email_hw_info(path: str | Path, candidates: tuple[str, ...] = ()) -> HwInfoDataset:
    """Body records first; Excel attachments fill rows whose body values are missing, with their own provenance."""
    source = Path(path)
    content: EmailContent = read_email(source)
    coded: list[SourceWarning] = list(content.warnings)
    text_warnings: list[str] = []
    records = _records_from_body(content, source_name=source.name, warnings=text_warnings)
    missing = {comparison_key(r.honda_part_number) for r in records if not r.s_number or not r.b_number}
    if not records or missing:
        attachment_records, attachment_coded = _records_from_attachments(
            content, source_name=source.name, candidates=candidates, warnings=text_warnings
        )
        coded.extend(attachment_coded)
        if not records:
            filling = attachment_records
            message = "No table in the body; values were taken from an Excel attachment."
        else:
            filling = [r for r in attachment_records if comparison_key(r.honda_part_number) in missing]
            message = f"{len(filling)} row(s) with missing S/B were completed from an Excel attachment."
        if filling:
            coded.append(SourceWarning(WarningCode.ATTACHMENT_FALLBACK_USED, message))
        records = records + filling
    coded.extend(SourceWarning(WarningCode.TABLE_PARTIAL, text) for text in text_warnings)
    if not records and not coded:
        coded.append(SourceWarning(WarningCode.NO_HW_DATA, "No HW table was found in the email body or its Excel attachments."))
    return HwInfoDataset(
        records=tuple(records),
        source_type=HwInfoSourceType.EMAIL,
        source_name=source.name,
        warnings=tuple(warning.message for warning in coded),
    )


def _records_from_body(content: EmailContent, *, source_name: str, warnings: list[str]) -> list[HwInfoRecord]:
    if content.html:
        records = parse_html_tables(content.html, source_name=source_name, warnings=warnings)
        if records:
            return records
    if content.text:
        return parse_plain_text_table(content.text, source_name=source_name, warnings=warnings)
    return []


def _records_from_attachments(
    content: EmailContent,
    *,
    source_name: str,
    candidates: tuple[str, ...],
    warnings: list[str],
) -> tuple[list[HwInfoRecord], list[SourceWarning]]:
    records: list[HwInfoRecord] = []
    coded: list[SourceWarning] = []
    for attachment in content.excel_attachments:
        if attachment.password_protected:
            coded.append(
                SourceWarning(
                    WarningCode.ATTACHMENT_PASSWORD_PROTECTED,
                    f"Attachment '{attachment.name}' is password-protected and was skipped.",
                )
            )
            continue
        grid_records, attachment_warnings = _read_attachment(attachment.name, attachment.data, source_name, candidates)
        if not grid_records and attachment_warnings:
            coded.append(SourceWarning(WarningCode.ATTACHMENT_UNREADABLE, attachment_warnings[0]))
        else:
            coded.extend(SourceWarning(WarningCode.TABLE_PARTIAL, text) for text in attachment_warnings)
        records.extend(grid_records)
    return records, coded


def _read_attachment(
    name: str,
    data: bytes,
    source_name: str,
    candidates: tuple[str, ...],
) -> tuple[list[HwInfoRecord], list[str]]:
    """Excel attachment parsed from memory; nothing is written to disk."""
    warnings: list[str] = []
    try:
        records, excel_warnings = read_excel_bytes(data, source_name=name)
    except HwInfoReadError as error:
        warnings.append(f"Attachment '{name}' could not be read: {error}")
        return [], warnings
    warnings.extend(f"Attachment '{name}': {warning}" for warning in excel_warnings)
    relabelled = [
        replace(
            record,
            source_type=HwInfoSourceType.EMAIL,
            source_name=source_name,
            source_location=f"Attachment {name}: {record.source_location}",
            source_row=record.source_row,
        )
        for record in records
    ]
    return relabelled, warnings
