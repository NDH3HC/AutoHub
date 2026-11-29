"""Basic specification section result: status rules, block wiring, raw preservation, and timing exclusion.

Synthetic slides only. The 62XS and 6SAAMMC sample figures are checked by the sample-backed test when present.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.kom.basic_membership import Membership, decide_membership
from app.core.kom.basic_result import assemble_basic
from app.core.kom.basic_section import slide_evidence
from app.core.kom.models import BlockType, SectionStatus
from app.core.pptx.pptx_handler import PptxHandler

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "KoM"
_SAMPLE_62XS = "62XS Development Requirement Document for Kick Off Meeting Rev08_.pptx"
_TITLE = "8. Engine & Vehicle basic specification"
_MATRIX = [["", "62XW", "62XS"], ["Engine type", "1.5L", "1.5L"], ["Transmission", "CVT", "CVT"]]
_POWER = [["Power", "66 kW/6000rpm"], ["Torque", "108 Nm/4800rpm"]]
_TIMING = [
    ["", "2025", "", "", "", "2026", "", "", "", ""],
    [""] + [str(d) for d in range(1, 10)],
    ["Milestone", "A", "", "B", "", "", "C", "", "", ""],
    ["Gate", "", "X", "", "", "", "", "Y", "", ""],
]
_UNCLASSIFIED = [["Alpha", "Beta", "Gamma"], ["x", "y", "z"], ["p", "q", "r"], ["s", "t", "u"]]


def _build(tmp_path: Path, slides: list[tuple[str | None, list]]) -> Path:
    prs = Presentation()
    for title, tables in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        if title:
            box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(8), Inches(0.5))
            box.text_frame.text = title
        for rows in tables:
            shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(0.5), Inches(1.5), Inches(8), Inches(2))
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    shape.table.cell(r, c).text = text
    path = tmp_path / "basic_result.pptx"
    prs.save(str(path))
    return path


def _assemble(tmp_path: Path, slides: list[tuple[str | None, list]]):
    path = _build(tmp_path, slides)
    with PptxHandler.open(path) as handler:
        evidence = tuple(slide_evidence(handler.get_slide_elements_detailed(n)) for n in range(1, handler.slide_count() + 1))
    memberships = decide_membership(evidence)
    return assemble_basic(evidence, memberships)


def test_variant_matrix_with_title_is_parsed(tmp_path: Path) -> None:
    result = _assemble(tmp_path, [(_TITLE, [_MATRIX])])
    assert result.status is SectionStatus.PARSED
    assert result.blocks[0].block_type is BlockType.VARIANT_MATRIX
    assert result.blocks[0].variant_keys == ("62XW", "62XS")


def test_power_torque_label_values_are_normalized_as_a_block(tmp_path: Path) -> None:
    result = _assemble(tmp_path, [(_TITLE, [_POWER])])
    block = result.blocks[0]
    assert block.block_type is BlockType.LABEL_VALUE
    assert {p.normalized_label for p in block.label_values} == {"power", "torque"}


def test_ambiguous_titled_slide_keeps_section_partial(tmp_path: Path) -> None:
    # Slide 2 carries the title with no specification content, so its membership is ambiguous.
    result = _assemble(tmp_path, [(_TITLE, [_MATRIX]), (_TITLE, [])])
    assert result.status is SectionStatus.PARTIALLY_PARSED
    assert any("ambiguous" in w for w in result.warnings)


def test_unnormalized_table_stays_available_and_keeps_section_partial(tmp_path: Path) -> None:
    result = _assemble(tmp_path, [(_TITLE, [_MATRIX, _UNCLASSIFIED])])
    assert result.status is SectionStatus.PARTIALLY_PARSED
    raw_blocks = [b for b in result.blocks if not (b.fields or b.label_values)]
    assert raw_blocks and raw_blocks[0].raw_rows[0] == ("Alpha", "Beta", "Gamma")


def test_timing_table_on_a_basic_slide_is_excluded_from_blocks(tmp_path: Path) -> None:
    result = _assemble(tmp_path, [(_TITLE, [_MATRIX, _TIMING])])
    assert all(b.layout_type not in {"timing-strip", "timing-grid", "schedule-axis"} for b in result.blocks)
    assert result.status is SectionStatus.PARSED


def test_no_basic_content_gives_not_found(tmp_path: Path) -> None:
    result = _assemble(tmp_path, [("Unrelated heading", [_UNCLASSIFIED])])
    assert result.status is SectionStatus.NOT_FOUND
    assert result.blocks == ()


def test_memberships_are_reported_per_slide_with_evidence(tmp_path: Path) -> None:
    result = _assemble(tmp_path, [(_TITLE, [_MATRIX]), (_TITLE, [])])
    by_slide = {d.slide_number: d for d in result.memberships}
    assert by_slide[1].decision is Membership.INCLUDED
    assert by_slide[2].decision is Membership.AMBIGUOUS
    assert by_slide[1].evidence


requires_samples = pytest.mark.skipif(
    not SAMPLES.is_dir(), reason=f"sample folder not available at the configured path: {SAMPLES}"
)


@requires_samples
def test_62xs_sample_basic_section_is_partially_parsed_with_matrix_and_membership() -> None:
    path = SAMPLES / _SAMPLE_62XS
    if not path.exists():
        pytest.skip("62XS sample not present")
    with PptxHandler.open(path) as handler:
        evidence = tuple(slide_evidence(handler.get_slide_elements_detailed(n)) for n in range(1, handler.slide_count() + 1))
    result = assemble_basic(evidence, decide_membership(evidence))
    assert result.status is SectionStatus.PARTIALLY_PARSED
    matrices = [b for b in result.blocks if b.block_type is BlockType.VARIANT_MATRIX]
    assert len(matrices) == 1
    assert matrices[0].variant_keys == ("62XW", "62XS")
    assert len(matrices[0].fields) == 22
