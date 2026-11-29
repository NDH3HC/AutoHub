"""Detailed PPTX reader: merged-cell origins, grouped-shape recursion, and unchanged existing handler APIs.

Synthetic decks only, generated in a temporary folder; no confidential sample content is committed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.pptx.pptx_handler import PptxHandler


@pytest.fixture
def grouped_deck(tmp_path: Path) -> Path:
    """Slide 1: a group with a nested text box and a nested 2x2 table with one merged cell pair."""
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    group = slide.shapes.add_group_shape()
    group.name = "Outer Group"
    inner_text = group.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(0.5))
    inner_text.name = "Nested Text"
    inner_text.text_frame.text = "Scope of Development Work"
    # python-pptx GroupShapes has no add_table; a table built at slide level is moved into the group as a real graphicFrame.
    staged = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1))
    staged.name = "Nested Table"
    table = staged.table
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(0, 0).text = "Merged header"
    table.cell(1, 0).text = "Left"
    table.cell(1, 1).text = "Right"
    group._element.append(staged._element)
    path = tmp_path / "grouped.pptx"
    presentation.save(str(path))
    return path


@pytest.fixture
def top_level_deck(tmp_path: Path) -> Path:
    """Slide 1: a top-level text box and a 2x2 table, with no groups. Used to confirm existing APIs."""
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(0.5))
    box.name = "Plain Text"
    box.text_frame.text = "Plain"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "A"
    table.cell(0, 1).text = "B"
    table.cell(1, 0).text = "C"
    table.cell(1, 1).text = "D"
    path = tmp_path / "plain.pptx"
    presentation.save(str(path))
    return path


def test_nested_text_and_table_are_found_with_group_depth(grouped_deck: Path) -> None:
    with PptxHandler.open(grouped_deck) as handler:
        elements = handler.get_slide_elements_detailed(1)

    texts = [block for block in elements.text_blocks if block.raw_text]
    assert [block.raw_text for block in texts] == ["Scope of Development Work"]
    assert texts[0].group_depth == 1
    assert texts[0].source.slide_number == 1
    assert texts[0].source.shape_name == "Nested Text"

    assert len(elements.tables) == 1
    assert elements.tables[0].group_depth == 1
    assert elements.tables[0].source.shape_name == "Nested Table"


def test_group_recursion_does_not_duplicate_shapes(grouped_deck: Path) -> None:
    with PptxHandler.open(grouped_deck) as handler:
        elements = handler.get_slide_elements_detailed(1)

    names = [block.source.shape_name for block in elements.text_blocks] + [t.source.shape_name for t in elements.tables]
    assert len(names) == len(set(names))
    assert "Outer Group" not in names


def test_merged_cell_origin_and_span_are_reported_inside_group(grouped_deck: Path) -> None:
    with PptxHandler.open(grouped_deck) as handler:
        table = handler.get_slide_elements_detailed(1).tables[0]

    origin = table.cell(0, 0)
    spanned = table.cell(0, 1)
    assert origin.is_merge_origin and origin.column_span == 2 and origin.row_span == 1
    assert spanned.is_spanned
    assert (spanned.origin_row, spanned.origin_column) == (0, 0)
    assert origin.normalized_text == "Merged header"
    assert table.merged_regions() == (origin,)


def test_existing_top_level_apis_return_the_same_shape(top_level_deck: Path) -> None:
    with PptxHandler.open(top_level_deck) as handler:
        shapes = handler.get_shapes(1)
        tables = handler.get_tables(1)

    assert [shape.name for shape in shapes] == ["Plain Text", "Table 2"]
    assert len(tables) == 1
    assert tables[0].slide_number == 1
    assert tables[0].rows == 2 and tables[0].columns == 2
    assert tables[0].values == (("A", "B"), ("C", "D"))


def test_existing_get_tables_does_not_descend_into_groups(grouped_deck: Path) -> None:
    with PptxHandler.open(grouped_deck) as handler:
        tables = handler.get_tables(1)

    assert tables == ()
