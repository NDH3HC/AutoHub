"""PptxHandler with the python-pptx engine: real generated presentations, no PowerPoint required."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.pptx.pptx_errors import (
    PresentationCorruptedError,
    PresentationNotFoundError,
    PptxHandlerError,
    SlideNotFoundError,
    UnsupportedPresentationError,
)
from app.core.pptx.pptx_handler import PptxHandler
from app.core.pptx.pptx_models import PptxEngineType, SlideInfo
from app.core.pptx.pptx_options import PptxOpenOptions


@pytest.fixture
def deck(tmp_path: Path) -> Path:
    """Three slides: a titled slide with text, a table slide with notes, and a hidden slide."""
    presentation = Presentation()
    title_only = presentation.slide_layouts[5]
    content = presentation.slide_layouts[1]

    first = presentation.slides.add_slide(content)
    first.shapes.title.text = "Cover"
    first.placeholders[1].text = "Welcome to the project"

    second = presentation.slides.add_slide(title_only)
    second.shapes.title.text = "Project Overview"
    table = second.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Status"
    table.cell(1, 0).text = "Brake"
    table.cell(1, 1).text = "Open"
    second.notes_slide.notes_text_frame.text = "Speaker note for overview"

    third = presentation.slides.add_slide(title_only)
    third.shapes.title.text = "Hidden Appendix"
    third._element.set("show", "0")

    path = tmp_path / "deck.pptx"
    presentation.save(str(path))
    return path


# --- open, close, metadata ----------------------------------------------------------

def test_open_reports_metadata_and_slide_count(deck) -> None:
    with PptxHandler.open(deck) as handler:
        info = handler.info()
        assert info.slide_count == 3
        assert info.engine is PptxEngineType.PYTHON_PPTX
        assert info.has_macros is False
        assert handler.engine_type is PptxEngineType.PYTHON_PPTX
        assert handler.protected is False


def test_close_is_idempotent_and_blocks_further_access(deck) -> None:
    handler = PptxHandler.open(deck)
    handler.close()
    handler.close()
    with pytest.raises(PptxHandlerError):
        handler.slide_count()


def test_context_manager_closes_on_exception(deck) -> None:
    holder: list[PptxHandler] = []
    with pytest.raises(RuntimeError):
        with PptxHandler.open(deck) as handler:
            holder.append(handler)
            raise RuntimeError("boom")
    with pytest.raises(PptxHandlerError):
        holder[0].slide_count()


def test_missing_presentation_raises_typed_error(tmp_path) -> None:
    with pytest.raises(PresentationNotFoundError):
        PptxHandler.open(tmp_path / "absent.pptx")


def test_unsupported_extension_is_rejected_before_opening(tmp_path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("not a deck")
    with pytest.raises(PptxHandlerError):
        PptxHandler.open(path)


def test_corrupted_presentation_raises_typed_error(tmp_path) -> None:
    path = tmp_path / "broken.pptx"
    path.write_bytes(b"this is not a zip package at all")
    with pytest.raises(PresentationCorruptedError):
        PptxHandler.open(path)


def test_invalid_mode_is_rejected(deck) -> None:
    with pytest.raises(ValueError):
        PptxHandler.open(deck, mode="write")


def test_read_and_edit_options_cannot_both_be_enabled(deck) -> None:
    with pytest.raises(PptxHandlerError):
        PptxHandler.open(deck, options=PptxOpenOptions(read_only=True, editable=True))


# --- slides, titles, text, shapes, tables, notes ------------------------------------

def test_list_slides_returns_plain_models_in_order(deck) -> None:
    with PptxHandler.open(deck) as handler:
        slides = handler.list_slides()
    assert [slide.number for slide in slides] == [1, 2, 3]
    assert all(isinstance(slide, SlideInfo) for slide in slides)
    assert [slide.title for slide in slides] == ["Cover", "Project Overview", "Hidden Appendix"]


def test_hidden_flag_and_notes_flag_are_reported(deck) -> None:
    with PptxHandler.open(deck) as handler:
        slides = handler.list_slides()
    assert slides[1].has_notes is True
    assert slides[0].has_notes is False
    assert slides[2].hidden is True
    assert slides[0].hidden is False


def test_slide_title_and_text_read_by_one_based_number(deck) -> None:
    with PptxHandler.open(deck) as handler:
        assert handler.get_slide_title(2) == "Project Overview"
        assert "Welcome to the project" in handler.get_slide_text(1)
        assert "Cover" in handler.get_slide_text(1)


def test_shapes_report_names_types_and_geometry(deck) -> None:
    with PptxHandler.open(deck) as handler:
        shapes = handler.get_shapes(2)
    assert shapes, "slide 2 has a title and a table"
    assert all(hasattr(shape, "shape_type") and hasattr(shape, "name") for shape in shapes)
    assert any(shape.shape_type == "TABLE" for shape in shapes)
    assert all(shape.width >= 0 and shape.height >= 0 for shape in shapes)


def test_tables_return_rows_columns_and_values(deck) -> None:
    with PptxHandler.open(deck) as handler:
        tables = handler.get_tables(2)
    assert len(tables) == 1
    assert tables[0].rows == 2 and tables[0].columns == 2
    assert tables[0].values == (("Item", "Status"), ("Brake", "Open"))
    assert tables[0].slide_number == 2


def test_notes_are_read_where_present_and_empty_elsewhere(deck) -> None:
    with PptxHandler.open(deck) as handler:
        assert handler.get_notes(2) == "Speaker note for overview"
        assert handler.get_notes(1) == ""


def test_slide_numbers_are_validated(deck) -> None:
    with PptxHandler.open(deck) as handler:
        with pytest.raises(SlideNotFoundError):
            handler.get_slide_title(0)
        with pytest.raises(SlideNotFoundError):
            handler.get_slide_title(4)


def test_find_text_reports_slide_and_shape(deck) -> None:
    with PptxHandler.open(deck) as handler:
        hits = handler.find_text("Brake")
        assert hits == ()  # table text is not in a text frame shape
        assert handler.find_text("Welcome") == ((1, next(s.name for s in handler.get_shapes(1) if "Welcome" in s.text)),)


def test_find_text_rejects_empty_search(deck) -> None:
    with PptxHandler.open(deck) as handler:
        with pytest.raises(PptxHandlerError):
            handler.find_text("")


# --- write operations on a temporary copy ---------------------------------------------

def _copy(deck: Path, tmp_path: Path) -> Path:
    target = tmp_path / "work.pptx"
    target.write_bytes(deck.read_bytes())
    return target


def test_replace_text_keeps_run_and_reports_count(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    with PptxHandler.open(work, mode="edit") as handler:
        count = handler.replace_text("Welcome", "Hello")
        assert count == 1
        assert "Hello to the project" in handler.get_slide_text(1)


def test_replace_text_does_not_change_the_source_until_saved(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    before = work.read_bytes()
    with PptxHandler.open(work, mode="edit") as handler:
        handler.replace_text("Welcome", "Hello")
    assert work.read_bytes() == before, "edits are in memory and only persisted by an explicit save"


def test_replace_placeholder_sets_placeholder_text(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    with PptxHandler.open(work, mode="edit") as handler:
        placeholders = [shape for shape in handler.get_shapes(1) if shape.placeholder_type is not None]
        content = next(shape for shape in placeholders if shape.placeholder_type != "TITLE")
        handler.replace_placeholder(1, content.name, "Replaced body")
        assert "Replaced body" in handler.get_slide_text(1)


def test_add_slide_appends_and_reports_new_count(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    with PptxHandler.open(work, mode="edit") as handler:
        assert handler.add_slide(layout_index=5) == 4
        assert handler.slide_count() == 4


def test_remove_slide_updates_order(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    with PptxHandler.open(work, mode="edit") as handler:
        handler.remove_slide(2)
        assert [slide.title for slide in handler.list_slides()] == ["Cover", "Hidden Appendix"]


def test_reorder_slide_moves_it_to_new_position(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    with PptxHandler.open(work, mode="edit") as handler:
        handler.reorder_slide(3, 1)
        assert [slide.title for slide in handler.list_slides()] == ["Hidden Appendix", "Cover", "Project Overview"]


def test_read_only_session_refuses_writes(deck) -> None:
    with PptxHandler.open(deck) as handler:
        with pytest.raises(PptxHandlerError):
            handler.replace_text("Welcome", "Hello")
        with pytest.raises(PptxHandlerError):
            handler.add_slide()


# --- save, save as, backup, atomic save ------------------------------------------------

def test_save_as_writes_new_file_and_reopens_with_changes(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    output = tmp_path / "out.pptx"
    with PptxHandler.open(work, mode="edit") as handler:
        handler.replace_text("Welcome", "Hello")
        result = handler.save_as(output)
    assert result == output and output.exists()
    with PptxHandler.open(output) as reopened:
        assert "Hello to the project" in reopened.get_slide_text(1)


def test_save_as_refuses_to_overwrite_the_source(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    with PptxHandler.open(work, mode="edit") as handler:
        with pytest.raises(PptxHandlerError):
            handler.save_as(work)


def test_save_as_rejects_non_presentation_destination(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    with PptxHandler.open(work, mode="edit") as handler:
        with pytest.raises(UnsupportedPresentationError):
            handler.save_as(tmp_path / "out.xlsx")


def test_save_as_leaves_no_temp_file_behind(deck, tmp_path) -> None:
    work = _copy(deck, tmp_path)
    output = tmp_path / "clean.pptx"
    with PptxHandler.open(work, mode="edit") as handler:
        handler.save_as(output)
    leftovers = [p for p in tmp_path.iterdir() if ".tmp" in p.name]
    assert leftovers == []


def test_save_as_keeps_existing_destination_when_save_fails(deck, tmp_path, monkeypatch) -> None:
    work = _copy(deck, tmp_path)
    output = tmp_path / "keep.pptx"
    output.write_bytes(b"previous good content")
    with PptxHandler.open(work, mode="edit") as handler:
        monkeypatch.setattr(
            "app.core.pptx.python_pptx_engine.PythonPptxEngine.save",
            lambda self, destination: (_ for _ in ()).throw(OSError("disk full")),
        )
        with pytest.raises(PptxHandlerError):
            handler.save_as(output)
    assert output.read_bytes() == b"previous good content", "the original destination must survive a failed save"


def test_logs_never_contain_slide_text(deck, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="autohub.pptx")
    with PptxHandler.open(deck) as handler:
        handler.list_slides()
        handler.get_slide_text(1)
    assert "Welcome to the project" not in caplog.text
    assert "Speaker note for overview" not in caplog.text


def test_engine_selection_is_python_pptx_for_auto(deck) -> None:
    with PptxHandler.open(deck, engine="auto") as handler:
        assert handler.engine_type is PptxEngineType.PYTHON_PPTX
