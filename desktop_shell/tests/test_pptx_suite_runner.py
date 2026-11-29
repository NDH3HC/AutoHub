"""PPTX Handler test suite, exercised through PptxHandlerTestSuite (the real suite path).

Presentations are generated in a temporary folder. Encrypted fixtures are real msoffcrypto files. COM is mocked here;
real PowerPoint runs live in test_pptx_com_integration.py and are opt-in.
"""

from __future__ import annotations

import glob
import hashlib
import io
import logging
import os
import tempfile
from pathlib import Path

import msoffcrypto
import pytest
from pptx import Presentation
from pptx.util import Inches

from app.core.pptx import powerpoint_com_engine as com
from app.core.pptx.pptx_errors import PowerPointComUnavailableError
from app.core.pptx.pptx_handler import PptxHandler
from app.testing.pptx_suite_runner import CATALOG, DEFAULT_SELECTED, PptxHandlerTestSuite
from app.testing.pptx_test_models import PptxTestStatus, SlideOption

NON_COM = tuple(c.id for c in CATALOG if not c.requires_com and not c.destructive)
WRITE = tuple(c.id for c in CATALOG if c.destructive)
COM = tuple(c.id for c in CATALOG if c.requires_com)
PASSWORD = "suite-secret-pw"


@pytest.fixture
def deck(tmp_path: Path) -> Path:
    presentation = Presentation()
    cover = presentation.slides.add_slide(presentation.slide_layouts[1])
    cover.shapes.title.text = "Cover"
    cover.placeholders[1].text = "AutoHub welcome text"
    content = presentation.slides.add_slide(presentation.slide_layouts[5])
    content.shapes.title.text = "Project Overview"
    box = content.shapes.add_textbox(Inches(1), Inches(3), Inches(4), Inches(1))
    box.text_frame.text = "Textbox detail"
    table = content.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(4), Inches(1)).table
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Status"
    table.cell(1, 0).text = "Brake"
    table.cell(1, 1).text = "Open"
    content.notes_slide.notes_text_frame.text = "Speaker note for the overview"
    presentation.slides.add_slide(presentation.slide_layouts[5])  # untitled slide
    path = tmp_path / "report.pptx"
    presentation.save(str(path))
    return path


@pytest.fixture
def encrypted(tmp_path: Path, deck: Path) -> Path:
    out = io.BytesIO()
    with open(deck, "rb") as source:
        msoffcrypto.OfficeFile(source).encrypt(PASSWORD, out)
    path = tmp_path / "protected.pptx"
    path.write_bytes(out.getvalue())
    return path


def _run(source: Path, ids: tuple[str, ...], *, password_candidates=None, **kwargs):  # noqa: ANN001, ANN003, ANN202
    # The UI supplies passwords when it constructs the suite; tests do the same, so there is one source of truth.
    suite = PptxHandlerTestSuite(password_candidates=password_candidates)
    return suite.run(
        source,
        ids,
        progress=lambda _t, _p: None,
        is_cancelled=kwargs.pop("is_cancelled", lambda: False),
        **kwargs,
    )


def _by_id(summary):  # noqa: ANN001, ANN202
    return {result.id: result for result in summary.results}


def _temp_dirs() -> set[str]:
    return {p for p in glob.glob(os.path.join(tempfile.gettempdir(), "autohub_pptx_test_*"))}


# --- read tests (1-8) -------------------------------------------------------------

def test_open_presentation_passes(deck) -> None:
    result = _by_id(_run(deck, ("pptx_open",)))["pptx_open"]
    assert result.status is PptxTestStatus.PASSED
    assert result.message == "Presentation opened successfully."


def test_read_presentation_information_reports_slide_size(deck) -> None:
    result = _by_id(_run(deck, ("pptx_info",)))["pptx_info"]
    assert result.status is PptxTestStatus.PASSED
    assert result.slide_count == 3


def test_list_slides_returns_structured_slide_options(deck) -> None:
    summary = _run(deck, ("pptx_list_slides",))
    assert summary.slides == (
        SlideOption(1, "Cover"),
        SlideOption(2, "Project Overview"),
        SlideOption(3, ""),
    )
    assert _by_id(summary)["pptx_list_slides"].slide_count == 3


def test_read_slide_title_uses_the_selected_slide(deck) -> None:
    result = _by_id(_run(deck, ("pptx_titles",), selected_slide=2))["pptx_titles"]
    assert result.status is PptxTestStatus.PASSED
    assert result.slide_number == 2
    assert result.slide_title == "Project Overview"


def test_read_slide_title_falls_back_to_first_slide_when_none_selected(deck) -> None:
    result = _by_id(_run(deck, ("pptx_titles",)))["pptx_titles"]
    assert result.slide_number == 1
    assert result.slide_title == "Cover"


def test_read_slide_text_is_previewed_and_bounded(deck) -> None:
    result = _by_id(_run(deck, ("pptx_text",), selected_slide=1))["pptx_text"]
    assert result.status is PptxTestStatus.PASSED
    assert "AutoHub welcome text" in (result.text_preview or "")
    assert result.text_truncated is False


def test_read_shapes_reports_the_slide_shapes(deck) -> None:
    result = _by_id(_run(deck, ("pptx_shapes",), selected_slide=2))["pptx_shapes"]
    assert result.status is PptxTestStatus.PASSED
    assert "shape(s) read" in result.message


def test_read_tables_counts_tables_in_the_deck(deck) -> None:
    result = _by_id(_run(deck, ("pptx_tables",)))["pptx_tables"]
    assert result.status is PptxTestStatus.PASSED
    assert "1 table(s) read." == result.message


def test_read_notes_returns_bounded_notes_preview(deck) -> None:
    result = _by_id(_run(deck, ("pptx_notes",), selected_slide=2))["pptx_notes"]
    assert result.status is PptxTestStatus.PASSED
    assert "Speaker note for the overview" in (result.text_preview or "")


# --- write tests on a temporary copy (9-13) -------------------------------------------

def test_write_tests_never_modify_the_source(deck) -> None:
    before = hashlib.sha256(deck.read_bytes()).hexdigest()
    summary = _run(deck, WRITE)
    assert all(r.status is PptxTestStatus.PASSED for r in summary.results), [r.message for r in summary.results]
    assert hashlib.sha256(deck.read_bytes()).hexdigest() == before


def test_replace_text_runs_on_a_temporary_copy(deck) -> None:
    result = _by_id(_run(deck, ("pptx_replace_text",)))["pptx_replace_text"]
    assert result.status is PptxTestStatus.PASSED
    assert result.message == "Test text replaced on a copy and saved."


def test_add_slide_runs_on_a_temporary_copy(deck) -> None:
    result = _by_id(_run(deck, ("pptx_add_slide",)))["pptx_add_slide"]
    assert result.status is PptxTestStatus.PASSED
    assert result.slide_count == 4


def test_save_as_reopens_the_copy(deck) -> None:
    result = _by_id(_run(deck, ("pptx_save_as",)))["pptx_save_as"]
    assert result.status is PptxTestStatus.PASSED
    assert result.slide_count == 3


def test_atomic_save_leaves_no_temp_file(deck) -> None:
    result = _by_id(_run(deck, ("pptx_atomic_save",)))["pptx_atomic_save"]
    assert result.status is PptxTestStatus.PASSED
    assert result.message == "Atomic replacement verified."


def test_backup_creates_a_copy(deck) -> None:
    result = _by_id(_run(deck, ("pptx_backup",)))["pptx_backup"]
    assert result.status is PptxTestStatus.PASSED


# --- COM tests through the suite (mocked, 14-16) -------------------------------------

@pytest.fixture
def com_mocked(monkeypatch):  # noqa: ANN001, ANN201
    from tests.test_pptx_com_mocked import FakePythonCom, FakeWin32

    state = {"win32": FakeWin32(), "pythoncom": FakePythonCom()}

    def _import():  # noqa: ANN202
        return state["pythoncom"], state["win32"]

    monkeypatch.setattr(com, "_import_com", _import)
    return state


def test_com_connection_passes_and_cleans_up(deck, com_mocked) -> None:
    result = _by_id(_run(deck, ("pptx_com_connection",)))["pptx_com_connection"]
    assert result.status is PptxTestStatus.PASSED
    assert result.message == "PowerPoint COM initialized and cleaned up successfully."
    assert com_mocked["win32"].created[0].quit_called is True
    assert com_mocked["pythoncom"].initialized == com_mocked["pythoncom"].uninitialized


def test_export_pdf_writes_to_output_directory(deck, com_mocked, tmp_path) -> None:
    out = tmp_path / "exports"
    out.mkdir()
    result = _by_id(_run(deck, ("pptx_export_pdf",), output_dir=out))["pptx_export_pdf"]
    assert result.status is PptxTestStatus.PASSED
    assert len(result.output_paths) == 1
    assert result.output_paths[0].parent == out
    assert result.output_paths[0].read_bytes().startswith(b"%PDF")
    assert com_mocked["win32"].created[0].quit_called is True


def test_export_pdf_refuses_existing_output_without_overwrite(deck, com_mocked, tmp_path) -> None:
    out = tmp_path / "exports"
    out.mkdir()
    (out / "report.pdf").write_bytes(b"%PDF existing")
    result = _by_id(_run(deck, ("pptx_export_pdf",), output_dir=out, overwrite=False))["pptx_export_pdf"]
    assert result.status is PptxTestStatus.FAILED
    assert "overwrite is not allowed" in result.message
    assert (out / "report.pdf").read_bytes() == b"%PDF existing"


def test_export_slide_images_preserves_slide_order(deck, com_mocked, tmp_path) -> None:
    out = tmp_path / "images"
    out.mkdir()
    result = _by_id(_run(deck, ("pptx_export_images",), output_dir=out))["pptx_export_images"]
    assert result.status is PptxTestStatus.PASSED
    names = [p.name for p in result.output_paths]
    assert names == sorted(names), "images must come back in slide order"
    assert len(names) == 3


def test_com_unavailable_is_skipped_not_failed(deck, monkeypatch) -> None:
    def unavailable():  # noqa: ANN202
        raise PowerPointComUnavailableError("pywin32 missing", operation="com_init")

    monkeypatch.setattr(com, "_import_com", unavailable)
    result = _by_id(_run(deck, ("pptx_com_connection",)))["pptx_com_connection"]
    assert result.status is PptxTestStatus.SKIPPED


# --- cancellation and failure cleanup (17-18) -----------------------------------------

def test_cancellation_marks_remaining_tests_cancelled(deck) -> None:
    calls = {"n": 0}

    def cancel_after_three() -> bool:
        calls["n"] += 1
        return calls["n"] > 3

    summary = _run(deck, NON_COM, is_cancelled=cancel_after_three)
    statuses = [r.status for r in summary.results]
    assert PptxTestStatus.CANCELLED in statuses
    assert summary.status is PptxTestStatus.CANCELLED


def test_cancellation_removes_temporary_copies(deck) -> None:
    before = _temp_dirs()
    calls = {"n": 0}

    def cancel_later() -> bool:
        calls["n"] += 1
        return calls["n"] > 6

    _run(deck, WRITE, is_cancelled=cancel_later)
    assert _temp_dirs() - before == set()


def test_failure_in_one_test_does_not_stop_others_and_cleans_up(deck, monkeypatch) -> None:
    before = _temp_dirs()

    def explode(self, needle, replacement):  # noqa: ANN001
        raise OSError("disk error while replacing")

    monkeypatch.setattr("app.core.pptx.python_pptx_engine.PythonPptxEngine.replace_text", explode)
    summary = _run(deck, ("pptx_replace_text", "pptx_info"))
    by = _by_id(summary)
    assert by["pptx_replace_text"].status is PptxTestStatus.FAILED
    assert by["pptx_info"].status is PptxTestStatus.PASSED
    assert "disk error" not in by["pptx_replace_text"].message, "raw exception text must not reach the UI"
    assert _temp_dirs() - before == set()


# --- encryption (19-20) --------------------------------------------------------------

def test_encrypted_presentation_opens_with_correct_password(encrypted) -> None:
    summary = _run(encrypted, ("pptx_open", "pptx_titles"), password_candidates=lambda: (PASSWORD,))
    assert all(r.status is PptxTestStatus.PASSED for r in summary.results), [r.message for r in summary.results]


def test_encrypted_presentation_without_password_fails_clearly(encrypted) -> None:
    result = _by_id(_run(encrypted, ("pptx_open",), password_candidates=lambda: ()))["pptx_open"]
    assert result.status is PptxTestStatus.FAILED
    assert result.message.startswith("This PowerPoint presentation is password protected.")


def test_password_candidates_are_tried_in_order_and_stop_at_first_success(encrypted, monkeypatch) -> None:
    from app.core.office import encrypted_office

    attempts: list[str] = []
    real = msoffcrypto.OfficeFile

    def recording(stream):  # noqa: ANN001
        office_file = real(stream)
        real_load = office_file.load_key

        def load_key(password=None, **kwargs):  # noqa: ANN001, ANN003
            attempts.append(password)
            return real_load(password=password, **kwargs)

        office_file.load_key = load_key
        return office_file

    monkeypatch.setattr(encrypted_office.msoffcrypto, "OfficeFile", recording)
    summary = _run(encrypted, ("pptx_open",), password_candidates=lambda: ("wrong-one", PASSWORD, "never-tried"))
    assert summary.results[0].status is PptxTestStatus.PASSED
    assert attempts == ["wrong-one", PASSWORD]


def test_no_password_appears_in_results_or_logs(encrypted, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    secret = "unique-suite-secret-4242"
    summary = _run(encrypted, ("pptx_open",), password_candidates=lambda: (secret,))
    text = " ".join(r.message for r in summary.results)
    assert secret not in text
    assert secret not in caplog.text


# --- selection and defaults ----------------------------------------------------------

def test_default_selection_is_read_only_and_excludes_writes_and_com() -> None:
    assert DEFAULT_SELECTED == {"pptx_open", "pptx_info", "pptx_list_slides", "pptx_titles", "pptx_text"}


def test_read_tests_refuse_com_engine_explicitly(deck) -> None:
    result = _by_id(_run(deck, ("pptx_open",), engine="com"))["pptx_open"]
    assert result.status is PptxTestStatus.FAILED
    assert "python-pptx" in result.message
