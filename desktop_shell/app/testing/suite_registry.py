"""Registry of Test-module suites: metadata the Overview cards and navigation are built from. Qt-free."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SuiteDefinition:
    """Overview card metadata. The sidebar keeps Overview / Suites / Results; the active suite selects the content."""

    id: str
    title: str
    description: str
    engine_description: str


EXCEL_SUITE = SuiteDefinition(
    id="excel_handler",
    title="Excel Handler",
    description="Hybrid Excel workbook handling tests.",
    engine_description="openpyxl + Excel COM",
)

PPTX_SUITE = SuiteDefinition(
    id="pptx_handler",
    title="PPTX Handler",
    description="Hybrid PowerPoint presentation handling tests.",
    engine_description="python-pptx + PowerPoint COM",
)

SUITES: tuple[SuiteDefinition, ...] = (EXCEL_SUITE, PPTX_SUITE)


def suite_by_id(suite_id: str) -> SuiteDefinition:
    return next(suite for suite in SUITES if suite.id == suite_id)
