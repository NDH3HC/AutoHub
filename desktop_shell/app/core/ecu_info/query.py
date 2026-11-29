"""Flattening, filtering and copy formatting of parsed ECU Info Sheets. No I/O and no Qt."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.ecu_info.models import EcuInfoSheet

COLUMNS: tuple[str, ...] = (
    "Event",
    "MP",
    "Destination",
    "ECU label",
    "Part number",
    "Calibration ID",
    "Diagnosis ID",
    "Boot SK1",
    "Boot SK2",
    "Boot SK3",
    "Excel row",
)


@dataclass(frozen=True, slots=True)
class VariantRow:
    """One variant as a flat table row, in the order of COLUMNS."""

    event: str
    mp: str
    destination: str
    ecu_label: str
    part_number: str
    calibration_id: str
    diagnosis_id: str
    sk1: str
    sk2: str
    sk3: str
    excel_row: int

    def cells(self) -> tuple[str, ...]:
        return (
            self.event,
            self.mp,
            self.destination,
            self.ecu_label,
            self.part_number,
            self.calibration_id,
            self.diagnosis_id,
            self.sk1,
            self.sk2,
            self.sk3,
            str(self.excel_row),
        )


def flatten(sheet: EcuInfoSheet) -> tuple[VariantRow, ...]:
    rows: list[VariantRow] = []
    for group in sheet.groups:
        for variant in group.variants:
            rows.append(
                VariantRow(
                    event=group.event,
                    mp=variant.main.mp or group.mp,
                    destination=variant.container.destination,
                    ecu_label=variant.container.ecu_label,
                    part_number=variant.main.part_number,
                    calibration_id=variant.main.calibration_id,
                    diagnosis_id=variant.main.diagnosis_id,
                    sk1=variant.boot.sk1,
                    sk2=variant.boot.sk2,
                    sk3=variant.boot.sk3,
                    excel_row=variant.excel_row,
                )
            )
    return tuple(rows)


def events(sheet: EcuInfoSheet) -> tuple[str, ...]:
    """Distinct event names in sheet order; blank events are left out."""
    return tuple(dict.fromkeys(group.event for group in sheet.groups if group.event))


def filter_rows(rows: tuple[VariantRow, ...], *, event: str | None, query: str) -> tuple[VariantRow, ...]:
    """Keep rows of `event` (None means all) whose cells contain every whitespace-separated query term."""
    terms = [term for term in query.casefold().split() if term]
    selected = []
    for row in rows:
        if event is not None and row.event != event:
            continue
        haystack = " ".join(row.cells()).casefold()
        if all(term in haystack for term in terms):
            selected.append(row)
    return tuple(selected)


def to_tsv(rows: tuple[VariantRow, ...]) -> str:
    """Tab-separated text with a header line, ready to paste into a spreadsheet."""
    lines = ["\t".join(COLUMNS)]
    lines.extend("\t".join(row.cells()) for row in rows)
    return "\n".join(lines)


def part_numbers(rows: tuple[VariantRow, ...]) -> str:
    """Part numbers one per line, skipping blanks and repeats while keeping order."""
    return "\n".join(dict.fromkeys(row.part_number for row in rows if row.part_number))
