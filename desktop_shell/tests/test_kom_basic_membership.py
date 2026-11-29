"""Basic specification membership: INCLUDED, EXCLUDED, AMBIGUOUS with evidence. Synthetic slides only."""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

from app.core.kom.basic_membership import Membership, decide_membership
from app.core.kom.basic_section import slide_evidence
from app.core.pptx.pptx_handler import PptxHandler

_TITLE = "8. Engine & Vehicle basic specification"
_SPEC = [["", "62XW", "62XS"], ["Engine type", "1.5L", "1.5L"], ["Transmission", "CVT", "CVT"]]
_LABEL_VALUE = [["Power", "66 kW/6000rpm"], ["Torque", "108 Nm/4800rpm"]]
# A timeline: year tokens over months in row 0, day numbers in row 1, a dense body; sized like the real schedule grids.
_TIMING = [
    ["", "2025", "", "", "", "2026", "", "", "", ""],
    [""] + [str(d) for d in range(1, 10)],
    ["Milestone", "A", "", "B", "", "", "C", "", "", ""],
    ["Gate", "", "X", "", "", "", "", "Y", "", ""],
]


def _slide(prs, title: str | None, tables: list[list[list[str]]]) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    if title:
        box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(8), Inches(0.5))
        box.text_frame.text = title
    for rows in tables:
        shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(0.5), Inches(1.5), Inches(8), Inches(2))
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                shape.table.cell(r, c).text = text


def _decisions(tmp_path: Path, slides: list[tuple[str | None, list]]):
    prs = Presentation()
    for title, tables in slides:
        _slide(prs, title, tables)
    path = tmp_path / "membership.pptx"
    prs.save(str(path))
    with PptxHandler.open(path) as handler:
        evidence = tuple(slide_evidence(handler.get_slide_elements_detailed(n)) for n in range(1, handler.slide_count() + 1))
    return {d.slide_number: d for d in decide_membership(evidence)}


def test_titled_slide_with_specification_content_is_included(tmp_path: Path) -> None:
    decisions = _decisions(tmp_path, [(_TITLE, [_SPEC])])
    assert decisions[1].decision is Membership.INCLUDED
    assert decisions[1].confidence == "high"


def test_title_only_slide_is_ambiguous_not_included(tmp_path: Path) -> None:
    decisions = _decisions(tmp_path, [(_TITLE, [])])
    assert decisions[1].decision is Membership.AMBIGUOUS


def test_timing_slide_with_the_title_is_excluded(tmp_path: Path) -> None:
    decisions = _decisions(tmp_path, [(_TITLE, [_TIMING])])
    assert decisions[1].decision is Membership.EXCLUDED
    assert any("schedule/timing" in note for note in decisions[1].evidence)


def test_untitled_specification_slide_with_other_section_number_is_excluded(tmp_path: Path) -> None:
    decisions = _decisions(
        tmp_path,
        [(_TITLE, [_SPEC]), ("10. Regulations overview", [_SPEC])],
    )
    assert decisions[2].decision is Membership.EXCLUDED


def test_untitled_specification_slide_without_any_number_is_excluded(tmp_path: Path) -> None:
    decisions = _decisions(tmp_path, [(_TITLE, [_SPEC]), (None, [_LABEL_VALUE])])
    assert decisions[2].decision is Membership.EXCLUDED
    assert any("no Basic evidence" in note for note in decisions[2].evidence)


def test_power_torque_slide_with_title_is_included_and_keeps_evidence(tmp_path: Path) -> None:
    decisions = _decisions(tmp_path, [(_TITLE, [_LABEL_VALUE])])
    assert decisions[1].decision is Membership.INCLUDED
    assert any("normalizable specification" in note for note in decisions[1].evidence)


def test_section_number_alone_does_not_include_a_slide(tmp_path: Path) -> None:
    # Slide 2 repeats the matching number 8 but has no Basic title and no specification content: no decision to include.
    decisions = _decisions(tmp_path, [(_TITLE, [_SPEC]), ("8. Something else", [])])
    assert 2 not in decisions
