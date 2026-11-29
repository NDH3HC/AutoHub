"""KoM Regulations & Hardware: detection, both layouts, section status, provenance, and the signal threshold.

Synthetic decks are generated in a temporary folder. Sample-backed checks run only when the sample folder exists and
never print or commit sample content.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.kom import regulations as regs
from app.core.kom.models import BlockType, SectionStatus
from app.core.kom.regulation_layouts import normalize_pivoted, normalize_row_oriented
from app.core.kom.regulation_section import assemble_regulations
from app.core.pptx.pptx_handler import PptxHandler

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples" / "KoM"
_SAMPLE_6WZX = "6WZX Development Requirement Document for Kick Off Meeting _rev05.pptx"
_SAMPLE_6SAAMMC = "6SAAMMC Development Requirement Document for Kick Off Meeting 20250127\u3000Toss.pptx"


def _table(slide, rows: list[list[str]], left: float = 1.0, top: float = 2.0, merge_row0_pairs: bool = False):
    shape = slide.shapes.add_table(len(rows), len(rows[0]), Inches(left), Inches(top), Inches(8), Inches(2))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            shape.table.cell(r, c).text = text
    if merge_row0_pairs:
        # Variant headers span their two country columns, as in the verified 6WZX pivoted table.
        table = shape.table
        for c in range(1, len(rows[0]) - 1):
            if rows[0][c] and not rows[0][c + 1]:
                table.cell(0, c).merge(table.cell(0, c + 1))
    return shape


def _deck(tmp_path: Path, slides: list[dict]) -> Path:
    """slides: each dict has optional 'title' (text) and 'tables' (list of row lists)."""
    presentation = Presentation()
    for spec in slides:
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        if spec.get("title"):
            box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(8), Inches(0.5))
            box.text_frame.text = spec["title"]
        for table in spec.get("tables", []):
            if isinstance(table, dict):
                _table(slide, table["rows"], merge_row0_pairs=table.get("merge", False))
            else:
                _table(slide, table)
    path = tmp_path / "synthetic.pptx"
    presentation.save(str(path))
    return path


def _elements(path: Path):
    with PptxHandler.open(path) as handler:
        return tuple(handler.get_slide_elements_detailed(n) for n in range(1, handler.slide_count() + 1))


PIVOTED_ROWS = [
    ["", "Project", "6AAA", "", "6AAB", ""],
    ["", "Countries", "Brazil", "Paraguay", "Brazil", "Paraguay"],
    ["Regulation", "Exhaust gas Emission", "Proconve-L8", "N/A", "Proconve-L8", "N/A"],
    ["", "OBD", "OBD-II", "N/A", "OBD-II", "N/A"],
    ["Hardware", "Catalyst spec", "Cat-1", "N/A", "Cat-2", "N/A"],
]
ROW_ORIENTED_ROWS = [
    ["Regulation", "Effective Date"],
    ["Emission", "1st January 2022"],
    ["EVAP", "1st January 2023"],
]


# --- constant and detection ---------------------------------------------------------

def test_signal_threshold_is_a_named_constant_with_evidence_note() -> None:
    assert regs.REGULATION_SIGNAL_THRESHOLD == 3
    assert regs.HEADER_SCAN_ROWS == 2


def test_title_and_pivoted_table_are_detected_as_a_title_candidate(tmp_path: Path) -> None:
    path = _deck(
        tmp_path,
        [{"title": "Target countries, EM/OBD/EVAPO regulations and Hardware", "tables": [{"rows": PIVOTED_ROWS, "merge": True}]}],
    )
    detection = regs.detect(_elements(path))
    assert len(detection.candidates) == 1
    assert detection.candidates[0].stage == "title"


def test_semantic_fallback_finds_a_row_table_without_title(tmp_path: Path) -> None:
    path = _deck(tmp_path, [{"tables": [ROW_ORIENTED_ROWS]}])
    detection = regs.detect(_elements(path))
    assert [c.stage for c in detection.candidates] == ["semantic"]


def test_body_word_matches_are_rejected(tmp_path: Path) -> None:
    schedule = [
        ["Event", "Milestone", "Notes"],
        ["Hardware review", "MP1", "Board hardware and emission test dates"],
        ["Check", "DAN", "Market release only"],
    ]
    path = _deck(tmp_path, [{"tables": [schedule]}])
    detection = regs.detect(_elements(path))
    assert detection.candidates == ()
    assert any("needs 3" in note for note in detection.rejected)


def test_threshold_is_applied_consistently(tmp_path: Path) -> None:
    # Two distinct domains (regulation, emission) in header and label cells: below the threshold of three.
    two_domains = [["Regulation", "Effective Date"], ["Emission", "2022"], ["Other", "2023"]]
    # Three distinct domains (regulation, emission, country) in header and label cells: meets the threshold.
    three_domains = [["Regulation", "Effective Date"], ["Emission", "2022"], ["Country", "2023"]]
    below_dir = tmp_path / "below"
    meets_dir = tmp_path / "meets"
    below_dir.mkdir()
    meets_dir.mkdir()
    below = _deck(below_dir, [{"tables": [two_domains]}])
    assert regs.detect(_elements(below)).candidates == ()
    meets = _deck(meets_dir, [{"tables": [three_domains]}])
    assert len(regs.detect(_elements(meets)).candidates) == 1


def test_divider_title_without_table_is_rejected_as_data(tmp_path: Path) -> None:
    path = _deck(tmp_path, [{"title": "Target countries, EM/OBD/EVAPO regulations and Hardware"}])
    detection = regs.detect(_elements(path))
    assert detection.candidates == ()
    assert any("title without a table" in note for note in detection.rejected)


# --- layouts ----------------------------------------------------------------------------

def test_pivoted_layout_normalizes_variant_by_country_entries(tmp_path: Path) -> None:
    path = _deck(tmp_path, [{"tables": [{"rows": PIVOTED_ROWS, "merge": True}]}])
    table = _elements(path)[0].tables[0]
    result = normalize_pivoted(table)
    assert result.layout == "PIVOTED"
    keys = [(e.variant, e.country) for e in result.entries]
    assert keys == [("6AAA", "Brazil"), ("6AAA", "Paraguay"), ("6AAB", "Brazil"), ("6AAB", "Paraguay")]


def test_pivoted_values_keep_group_sub_label_and_source_cell(tmp_path: Path) -> None:
    path = _deck(tmp_path, [{"tables": [{"rows": PIVOTED_ROWS, "merge": True}]}])
    table = _elements(path)[0].tables[0]
    entry = normalize_pivoted(table).entries[0]
    first = entry.values[0]
    assert first.field_group == "Regulation"
    assert first.sub_field == "Exhaust gas Emission"
    assert first.value == "Proconve-L8"
    assert (first.source.row, first.source.column) == (2, 2)
    groups = [v.field_group for v in entry.values]
    assert groups == ["Regulation", "Regulation", "Hardware"]


def test_row_oriented_layout_keeps_one_entry_per_row(tmp_path: Path) -> None:
    path = _deck(tmp_path, [{"tables": [ROW_ORIENTED_ROWS]}])
    table = _elements(path)[0].tables[0]
    result = normalize_row_oriented(table)
    assert result.layout == "ROW_ORIENTED"
    assert [e.values[0].field_group for e in result.entries] == ["Emission", "EVAP"]
    assert all(v.source.column == 1 for e in result.entries for v in e.values)


# --- section status and provenance -----------------------------------------------------

def test_section_with_both_layouts_is_parsed_and_keeps_both_blocks(tmp_path: Path) -> None:
    path = _deck(
        tmp_path,
        [
            {"tables": [ROW_ORIENTED_ROWS]},
            {"title": "Target countries, EM/OBD/EVAPO regulations and Hardware", "tables": [PIVOTED_ROWS]},
        ],
    )
    section, normalized = assemble_regulations(regs.detect(_elements(path)))
    assert section.status is SectionStatus.PARSED
    assert [b.source.slide_number for b in section.blocks] == [1, 2]
    assert {b.block_type for b in section.blocks} == {BlockType.ROW_TABLE, BlockType.PIVOTED_TABLE}
    assert len(normalized) == 2


def test_block_keeps_raw_rows_and_slide_provenance(tmp_path: Path) -> None:
    path = _deck(tmp_path, [{"title": "Target countries, EM/OBD/EVAPO regulations and Hardware", "tables": [PIVOTED_ROWS]}])
    section, _ = assemble_regulations(regs.detect(_elements(path)))
    block = section.blocks[0]
    assert block.raw_rows[0][1] == "Project"
    assert block.source.slide_number == 1
    assert block.source.shape_name


def test_unsupported_block_makes_section_partial_and_keeps_raw(tmp_path: Path) -> None:
    unsupported_shape = [
        ["Regulation", "Emission", "Hardware", "Market"],
        ["X", "Y", "Z", "W"],
        ["Regulation", "Emission", "Hardware", "Market"],
    ]
    path = _deck(tmp_path, [{"tables": [ROW_ORIENTED_ROWS, unsupported_shape]}])
    section, normalized = assemble_regulations(regs.detect(_elements(path)))
    assert section.status is SectionStatus.PARTIALLY_PARSED
    assert any(b.block_type is BlockType.GENERIC_TABLE for b in section.blocks)
    assert any(w.code == "REGULATION_LAYOUT_UNSUPPORTED" for w in section.warnings)
    assert any(b.raw_rows for b in section.blocks if b.block_type is BlockType.GENERIC_TABLE)


def test_no_candidates_gives_not_found_without_fabricated_entries(tmp_path: Path) -> None:
    path = _deck(tmp_path, [{"tables": [[["Name", "Value"], ["a", "1"]]]}])
    section, normalized = assemble_regulations(regs.detect(_elements(path)))
    assert section.status is SectionStatus.NOT_FOUND
    assert section.blocks == ()
    assert normalized == {}


# --- sample-backed --------------------------------------------------------------------

requires_samples = pytest.mark.skipif(
    not SAMPLES.is_dir(), reason=f"sample folder not available at the configured path: {SAMPLES}"
)


@requires_samples
def test_6wzx_sample_regulations_section_is_parsed_with_expected_entries() -> None:
    path = SAMPLES / _SAMPLE_6WZX
    if not path.exists():
        pytest.skip("6WZX sample not present")
    section, normalized = assemble_regulations(regs.detect(_elements(path)))
    assert section.status is SectionStatus.PARSED
    assert sorted(section.source_slides) == [43, 44]
    counts = sorted(len(t.entries) for t in normalized.values())
    assert counts == [4, 5]


@requires_samples
def test_6saammc_sample_regulations_is_not_found() -> None:
    path = SAMPLES / _SAMPLE_6SAAMMC
    if not path.exists():
        pytest.skip("6SAAMMC sample not present")
    section, normalized = assemble_regulations(regs.detect(_elements(path)))
    assert section.status is SectionStatus.NOT_FOUND
    assert normalized == {}
