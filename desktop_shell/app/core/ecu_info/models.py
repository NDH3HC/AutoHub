"""Typed models for the ECU Info Sheet: CR header facts and the Factory_event variants. No I/O, no Qt."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ContainerRecord:
    """Container side of a variant: drawing description, destination and ECU label."""

    description: str = ""
    destination: str = ""
    ecu_label: str = ""


@dataclass(frozen=True, slots=True)
class MainRecord:
    """Main software of a variant: MP, part number, calibration ID and diagnosis ID."""

    mp: str = ""
    part_number: str = ""
    calibration_id: str = ""
    diagnosis_id: str = ""


@dataclass(frozen=True, slots=True)
class BootRecord:
    """Boot software of a variant: MP, security keys SK1 to SK3, calibration ID and diagnosis ID."""

    mp: str = ""
    sk1: str = ""
    sk2: str = ""
    sk3: str = ""
    calibration_id: str = ""
    diagnosis_id: str = ""


@dataclass(frozen=True, slots=True)
class EcuVariant:
    """One variant row of the Factory_event table; `excel_row` is the 1-based row in the embedded sheet."""

    excel_row: int
    container: ContainerRecord
    main: MainRecord
    boot: BootRecord


@dataclass(frozen=True, slots=True)
class EcuAttribute:
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class EcuGroup:
    """One ECU event: its MP and ECU-level attributes, shared by the variants below it."""

    event: str
    mp: str
    attributes: tuple[EcuAttribute, ...]
    variants: tuple[EcuVariant, ...]
    section_name: str = ""


@dataclass(frozen=True, slots=True)
class EcuInfoSheet:
    """A CR workbook's ECU Info Sheet: header facts from the CR and the Factory_event groups."""

    source_name: str
    my: str
    project: str
    engine_family: str
    groups: tuple[EcuGroup, ...]

    @property
    def variant_count(self) -> int:
        return sum(len(group.variants) for group in self.groups)
