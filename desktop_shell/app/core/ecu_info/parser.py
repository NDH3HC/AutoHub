"""Header-driven parser for the embedded ECU Info Sheet "Factory_event" sheet.

Columns are found from the header row, not fixed letters, so shifted or missing columns still load.
Works on an in-memory grid, so it has no Excel or Qt dependency.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.core.ecu_info.errors import EcuInfoError
from app.core.ecu_info.grid import SheetGrid
from app.core.ecu_info.models import (
    BootRecord,
    ContainerRecord,
    EcuAttribute,
    EcuGroup,
    EcuInfoSheet,
    EcuVariant,
    MainRecord,
)

SHEET_NAME = "factory_event"
ENGINE_FAMILY_SHEET = "1) issue cr"

_HEADER_SEARCH_ROWS = 60
_GENERAL_SEARCH_ROWS = 15
_EXAMPLE_LABELS = {"example", "calibration label"}
_ENGINE_FAMILY_LABEL = "engine family"
_CR_END_LABEL = "confirm at project kickoff"


def normalize(value: Any) -> str:
    """Casefolded, whitespace-collapsed text; NFKC folds half-width kana and full-width spaces."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value))).strip().casefold()


def has_value(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


_WHITESPACE = re.compile(r"\s+")
_VALID_MP = re.compile(r"MP(?:\d+x?|x)", re.IGNORECASE)


def normalize_display_text(value: Any) -> str:
    """Line breaks, tabs and repeated spaces become one space; hyphens and other characters are kept."""
    return _WHITESPACE.sub(" ", _text(value)).strip()


def is_valid_mp(value: Any) -> bool:
    """A variant's MP is MP followed by digits, optionally with an x marker (MP1, MP4, MPx). Anything else is rejected."""
    return bool(_VALID_MP.fullmatch(normalize_display_text(value)))


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


@dataclass(frozen=True, slots=True)
class HeaderRule:
    """`pattern` matches the start of a normalized header; `occurrence` picks one of repeated headers."""

    pattern: str
    section: str
    field: str
    occurrence: int | None = 1
    edge: str = "first"


HEADER_RULES: tuple[HeaderRule, ...] = (
    HeaderRule(r"event\b", "ecu", "Event"),
    HeaderRule(r"mp no", "ecu", "MP", occurrence=1),
    HeaderRule(r"mp no", "main", "MP", occurrence=2),
    HeaderRule(r"mp no", "boot", "MP", occurrence=3),
    HeaderRule(r"ecu hard type", "ecu", "EcuHardware"),
    HeaderRule(r"ccp measurement", "ecu", "CCPMeasurement"),
    HeaderRule(r"ccp can1 or ccp can2", "ecu", "CCPCanChannel"),
    HeaderRule(r"vin diag", "ecu", "VINDiag"),
    HeaderRule(r"immobi code config", "ecu", "ImmobiCodeConfig"),
    HeaderRule(r"immobi", "ecu", "Immobi"),
    HeaderRule(r"security key identifier", "ecu", "SecurityKeyIdentifier"),
    HeaderRule(r"security key", "ecu", "SecurityKey"),
    HeaderRule(r"pver name", "ecu", "PVERName"),
    HeaderRule(r"rom check", "ecu", "ROMCheck"),
    HeaderRule(r"tuning protection", "ecu", "TuningProtection"),
    HeaderRule(r"lv2 monitoring", "ecu", "Lv2Monitoring"),
    HeaderRule(r"fi-tm version check", "ecu", "FITMVersionCheck"),
    HeaderRule(r"description by drawing", "container", "DescriptionByDrawing", edge="last"),
    HeaderRule(r"destination", "container", "Destination"),
    HeaderRule(r"ecu label", "container", "EcuLabel"),
    HeaderRule(r"part no", "main", "NumCompID"),
    HeaderRule(r"calibration id", "main", "NumProgID", occurrence=1),
    HeaderRule(r"calibration id", "boot", "NumProgID", occurrence=2),
    HeaderRule(r"diagnosis id", "main", "NumReWrecuid", occurrence=1),
    HeaderRule(r"diagnosis id", "boot", "NumReWrecuid", occurrence=2),
    HeaderRule(r"security type.*\bsk([123])\b", "boot", r"SK\1", occurrence=None),
)

# Ecu-level columns shown as label/value attributes, in display order.
ECU_ATTRIBUTE_FIELDS: tuple[tuple[str, str], ...] = (
    ("EcuHardware", "ECU hard type"),
    ("CCPMeasurement", "CCP measurement"),
    ("CCPCanChannel", "CCP CAN1 or CCP CAN2"),
    ("VINDiag", "VIN diag"),
    ("Immobi", "Immobi"),
    ("ImmobiCodeConfig", "Immobi code config"),
    ("SecurityKey", "Security key"),
    ("SecurityKeyIdentifier", "Security key identifier"),
    ("PVERName", "PVER name"),
    ("ROMCheck", "ROM check"),
    ("TuningProtection", "Tuning protection"),
    ("Lv2Monitoring", "Lv2 monitoring"),
    ("FITMVersionCheck", "FI-TM version check"),
)

Grid = SheetGrid


def _find_header_row(grid: Grid) -> int:
    last = min(grid.last_row, grid.first_row + _HEADER_SEARCH_ROWS)
    for row in range(grid.first_row, last + 1):
        texts = [normalize(grid.value(row, col)) for col in range(grid.first_col, grid.last_col + 1)]
        if (
            any(re.match(r"event\b", t) for t in texts)
            and any(t.startswith("mp no") for t in texts)
            and any(t.startswith("part no") for t in texts)
        ):
            return row
    raise EcuInfoError("header row with Event, MP No. and PART NO. was not found")


def _map_headers(grid: Grid, row: int) -> dict[str, dict[str, int]]:
    """section -> field -> column. Rules are tried in order; the first matching pattern claims a cell."""
    patterns = list(dict.fromkeys(rule.pattern for rule in HEADER_RULES))
    seen = {pattern: 0 for pattern in patterns}
    columns: dict[str, dict[str, int]] = {}
    for col in range(grid.first_col, grid.last_col + 1):
        if not has_value(grid.value(row, col)):
            continue
        text = normalize(grid.value(row, col))
        pattern = next((p for p in patterns if re.match(p, text)), None)
        if pattern is None:
            continue
        seen[pattern] += 1
        match = re.match(pattern, text)
        first_col, last_col = grid.col_span(row, col)
        for rule in HEADER_RULES:
            if rule.pattern == pattern and rule.occurrence in (None, seen[pattern]):
                field = match.expand(rule.field)
                columns.setdefault(rule.section, {})[field] = last_col if rule.edge == "last" else first_col
    return columns


def _read_general_info(grid: Grid, header_row: int) -> dict[str, str]:
    """The value sits immediately left of its label, e.g. [27.0MY][MY][62XS][Project]."""
    labels = {"MY": "my", "Project": "project"}
    found: dict[str, str] = {}
    last = min(header_row, grid.first_row + _GENERAL_SEARCH_ROWS)
    for row in range(grid.first_row, last + 1):
        for col in range(grid.first_col + 1, grid.last_col + 1):
            text = normalize(grid.value(row, col))
            for field, label in labels.items():
                if text == label and field not in found:
                    found[field] = _text(grid.merged_value(row, col - 1))
    if "Project" not in found:
        raise EcuInfoError("Project label was not found above the header row")
    return {"my": found.get("MY", ""), "project": found["Project"]}


def _read_engine_family(grid: Grid) -> str:
    """Engine family of the "1) Issue CR" sheet: the entry whose YES flag sits under an Engine family header."""
    headers = [
        (row, col)
        for row in range(grid.first_row, grid.last_row + 1)
        for col in range(grid.first_col, grid.last_col + 1)
        if normalize(grid.value(row, col)) == _ENGINE_FAMILY_LABEL
    ]
    if not headers:
        raise EcuInfoError("Engine family header was not found")
    header_columns = sorted({col for _, col in headers})
    for row in range(headers[0][0] + 1, grid.last_row + 1):
        if any(
            normalize(grid.value(row, col)).startswith(_CR_END_LABEL)
            for col in range(grid.first_col, grid.last_col + 1)
        ):
            break
        for col in header_columns:
            if normalize(grid.value(row, col)) != "yes":
                continue
            for next_col in range(col + 1, grid.last_col + 1):
                lines = _text(grid.value(row, next_col)).splitlines()
                if lines:
                    return lines[0].strip()
    raise EcuInfoError("no engine family is marked YES")


def read_engine_family(grid: Grid) -> str:
    """Public entry point; returns an empty string when the sheet has no engine family entry."""
    try:
        return _read_engine_family(grid)
    except EcuInfoError:
        return ""


def parse_factory_event(grid: Grid, *, source_name: str, engine_family: str = "") -> EcuInfoSheet:
    """Parse the Factory_event grid into typed groups, one per ECU event."""
    header_row = _find_header_row(grid)
    columns = _map_headers(grid, header_row)
    ecu_cols = columns.get("ecu", {})
    container_cols = columns.get("container", {})
    main_cols = columns.get("main", {})
    boot_cols = columns.get("boot", {})
    if "Event" not in ecu_cols or "NumCompID" not in main_cols:
        raise EcuInfoError("Event or PART NO. column was not found in the header row")

    general = _read_general_info(grid, header_row)
    event_col = ecu_cols["Event"]
    first_data_row = header_row + 1
    while first_data_row <= grid.last_row and normalize(grid.value(first_data_row, event_col)) in _EXAMPLE_LABELS:
        first_data_row += 1

    section_cols = [c for cols in (container_cols, main_cols, boot_cols) for c in cols.values()]
    part_col = main_cols["NumCompID"]

    mp_cols = [cols["MP"] for cols in (main_cols, ecu_cols) if "MP" in cols]

    def row_mp(r: int) -> str:
        """The row's own MP cell: the main section's MP first, then the ECU-section MP of the same row."""
        return next((t for t in (_text(grid.merged_value(r, c)) for c in mp_cols) if t), "")

    # Blank rows and section titles continue the table; any other populated row ends it, so content below is ignored.
    rows: list[int] = []
    titles: dict[int, str] = {}
    for row in range(first_data_row, grid.last_row + 1):
        if any(has_value(grid.value(row, c)) for c in section_cols):
            # Only a row with a valid MP is a variant candidate; rejected rows never reach grouping.
            if is_valid_mp(row_mp(row)):
                rows.append(row)
        elif _is_section_title(grid, row, section_cols):
            titles[row] = _text(grid.merged_value(row, grid.first_col))
        elif any(has_value(grid.value(row, c)) for c in range(grid.first_col, grid.last_col + 1)):
            break

    # Trailing rows holding only "-" placeholders are not variants.
    while rows and not has_value(grid.value(rows[-1], part_col)):
        rows.pop()
    if not rows:
        raise EcuInfoError("no variant rows were found below the header row")

    def read(r: int, cols: dict[str, int]) -> dict[str, str]:
        return {field: _text(grid.merged_value(r, col)) for field, col in cols.items()}

    groups: list[EcuGroup] = []
    section_name = ""
    group_rows: list[int] = []
    group_head = rows[0]
    for row in sorted(set(rows) | set(titles)):
        if row in titles:
            # A new section starts; the rows that follow belong to it.
            if group_rows:
                groups.append(_group(grid, group_head, group_rows, ecu_cols, container_cols, main_cols, boot_cols, section_name))
                group_rows = []
            section_name = titles[row]
            continue
        # Only an event name starts a new event; an MP repeated on a continuation row does not.
        starts_group = not group_rows or has_value(grid.value(row, event_col))
        if starts_group and group_rows:
            groups.append(_group(grid, group_head, group_rows, ecu_cols, container_cols, main_cols, boot_cols, section_name))
            group_rows = []
        if not group_rows:
            group_head = row
        group_rows.append(row)
    if group_rows:
        groups.append(_group(grid, group_head, group_rows, ecu_cols, container_cols, main_cols, boot_cols, section_name))
    # Only events with at least one valid MP variant remain; an event with none never reaches the UI.
    groups = [group for group in groups if group.variants]
    if not groups:
        raise EcuInfoError("no valid ECU variants (with an MP value) were found below the header row")

    return EcuInfoSheet(
        source_name=source_name,
        my=general["my"],
        project=general["project"],
        engine_family=engine_family,
        groups=tuple(groups),
    )


def _is_section_title(grid: Grid, row: int, section_cols: list[int]) -> bool:
    """A row whose only value is one text cell at the event column: a configuration section title, not a variant."""
    title = _text(grid.merged_value(row, grid.first_col))
    if not title or normalize(title) in _EXAMPLE_LABELS or normalize(title).startswith(_CR_END_LABEL):
        return False
    populated = [c for c in range(grid.first_col, grid.last_col + 1) if has_value(grid.value(row, c))]
    return len(populated) == 1 and populated[0] == grid.first_col and not any(has_value(grid.value(row, c)) for c in section_cols)


def _group(
    grid: Grid,
    head_row: int,
    rows: list[int],
    ecu_cols: dict[str, int],
    container_cols: dict[str, int],
    main_cols: dict[str, int],
    boot_cols: dict[str, int],
    section_name: str,
) -> EcuGroup:
    """One event: its head row gives the event and attributes, and every row of the block gives a variant."""

    def read(r: int, cols: dict[str, int]) -> dict[str, str]:
        return {field: _text(grid.merged_value(r, col)) for field, col in cols.items()}

    head = read(head_row, ecu_cols)
    attributes = tuple(
        EcuAttribute(label, head.get(field, ""))
        for field, label in ECU_ATTRIBUTE_FIELDS
        if head.get(field, "")
    )
    variants = tuple(
        EcuVariant(
            excel_row=r,
            container=_container(read(r, container_cols)),
            main=_main(read(r, main_cols)),
            boot=_boot(read(r, boot_cols)),
        )
        for r in rows
    )
    return EcuGroup(
        event=normalize_display_text(head.get("Event", "")),
        mp=normalize_display_text(head.get("MP", "")),
        attributes=attributes,
        variants=variants,
        section_name=section_name,
    )


def _container(values: dict[str, str]) -> ContainerRecord:
    return ContainerRecord(
        description=values.get("DescriptionByDrawing", ""),
        destination=values.get("Destination", ""),
        ecu_label=values.get("EcuLabel", ""),
    )


def _main(values: dict[str, str]) -> MainRecord:
    return MainRecord(
        mp=values.get("MP", ""),
        part_number=values.get("NumCompID", ""),
        calibration_id=values.get("NumProgID", ""),
        diagnosis_id=values.get("NumReWrecuid", ""),
    )


def _boot(values: dict[str, str]) -> BootRecord:
    return BootRecord(
        mp=values.get("MP", ""),
        sk1=values.get("SK1", ""),
        sk2=values.get("SK2", ""),
        sk3=values.get("SK3", ""),
        calibration_id=values.get("NumProgID", ""),
        diagnosis_id=values.get("NumReWrecuid", ""),
    )
